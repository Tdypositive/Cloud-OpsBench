"""Native paired delivery audit. Frozen answers, no provider or scoring calls."""

from collections import Counter
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import cdea_gap_guidance as old
import cdea_integrated as new
from controller87 import (
    stage,
    read,
    engine,
    REPO,
    need,
    digest,
    dump,
    metadata_canary,
    tool_steps,
    signature,
    REMINDER,
)
from diagnostic_isolation_probe import guarded_completion, verify_isolation
from native_main_experiment import make_plan, verify_plan, write_execution, arm_record
from native_treatment import execute
from replay91 import bind, check_source

SETTINGS = dict(tools=40, models=40, diagnostic_tokens=4096, review_tokens=16384)


def replay(rec, folder, integrated, follow=None):
    from runtime.core import OutputParser, ToolExecutor

    saved = read(rec[0])["steps"][: rec[2]]
    orig = tool_steps(rec)
    short = any(
        s["action_name"] == "ReuseObservation"
        or OutputParser().parse(s["raw_model_output"]).get("action_name") == "Submit"
        for s in saved[:-1]
    )
    prefix = orig if short else saved[:-1]
    if follow is not None:
        prefix = prefix[: follow - 1]
        orig = [s for s in prefix if s["action_type"] == "tool"]
    case = "boutique/" + "/".join(rec[1])
    sent, drift, calls, extra = [], [], [], []
    run = ToolExecutor.execute

    def invoke(executor, name, args):
        i = len(calls)
        calls.append(name)
        actual = run(executor, name, args)
        if i < len(orig):
            s = orig[i]
            need((name, args) == (s["action_name"], s["action_input"]), "Changed query")
            if (actual["observation"], actual["error"]) != (s["observation"], s.get("error")):
                drift.append(s["step_id"])
                return dict(
                    success=not s.get("error"),
                    observation=s["observation"],
                    error=s.get("error"),
                    latency=0.0,
                )
        return actual

    def respond(**kw):
        i = len(sent)
        prompt = kw["messages"][0]["content"]
        sent.append(prompt)
        answer = (prefix[i] if i < len(prefix) else saved[-1])["raw_model_output"]
        if follow and i >= len(prefix) and old.MARKER in prompt:
            packet = json.loads(prompt.split(old.MARKER)[1].splitlines()[0])
            if "check" in packet:
                w = packet["check"]
                extra.append(packet["goals"][0])
                answer = (
                    "Thought: Inspect the proposed observation.\nAction: "
                    + w["tool"]
                    + "\nAction Input: "
                    + json.dumps(w["arguments"], sort_keys=True)
                )
        return NS(
            choices=[NS(message=NS(content=answer), finish_reason="stop")],
            usage=NS(
                prompt_tokens=10,
                completion_tokens=5,
                model_dump=lambda **kw: dict(prompt_tokens=10, completion_tokens=5),
            ),
            model="fixture",
            id=str(i),
        )

    version = new if integrated else old
    flags = dict(evidence_guidance=integrated, gap_guidance=not integrated)
    with metadata_canary(REPO / "benchmark" / case) as audit, patch.object(ToolExecutor, "execute", invoke):
        sdk = NS(chat=NS(completions=NS(create=guarded_completion(respond, audit))))
        result = execute(
            REPO,
            case,
            folder,
            cdea=True,
            asrs=False,
            settings=SETTINGS,
            model="fixture",
            temperature=0,
            qwen=False,
            sdk=sdk,
            **flags,
        )
    verify_isolation(audit)
    trace, ledger, advice = [read(folder / (n + ".json")) for n in ("trace", "ledger", "advice")]
    steps = trace["steps"]
    need(result["cdea_policy_version"] == version.POLICY and not read(folder / "reviews.json"), "Policy")
    need(len(calls) == result["tools"] == len(ledger) == len(orig) + len(extra), "Unexpected read")
    need(
        len(sent) == len(steps) == len(prefix) + len(extra) + 1 and steps[-1]["action_type"] == "submit",
        "Unexpected request",
    )
    need(all(s["prompt"] == msg and msg.endswith(REMINDER) for s, msg in zip(steps, sent)), "Delivery")
    bind(orig, [s for s in steps if s["action_type"] == "tool"][: len(orig)])
    version.verify(trace, ledger, advice)
    events = []
    for row in advice:
        p = row["packet"]
        if p:
            check_source(steps, steps[row["request"] - 1], p["refs"])
            tag = (
                p["goals"][0]
                if "check" in p
                else "filters"
                if "minimal_relaxations" in p
                else "topology"
                if "test" in p
                else "route_delta"
                if "observation" in p
                else "reuse"
            )
            events.append([row["request"], tag, len(p["refs"]), row["reason"]])
    return dict(
        events=events,
        short=short,
        drift=drift,
        tools=len(orig),
        extra=extra,
        failed_extra=sum(bool(s.get("error")) for s in steps[len(prefix) : -1]),
        unknown_extra=sum(e["status"] != "observed" for e in ledger[len(orig) :]),
    ), steps


def audit(records, root):
    rows = []
    for i, rec in enumerate(records, 1):
        folder = root / str(i)
        a, base = replay(rec, folder / "v1", False)
        b, trial = replay(rec, folder / "v2", True)
        need(
            a["drift"] == b["drift"]
            and all(signature(x) == signature(y) for x, y in zip(base, trial, strict=True)),
            "Changed prefix",
        )
        if i == 1:
            case = "boutique/" + "/".join(rec[1])
            plan = make_plan(
                REPO,
                [case],
                cohort_digest="offline",
                model="fixture",
                temperature=0,
                qwen=False,
                settings=SETTINGS,
                seed=93,
                selected_arms=["native_baseline", "native_cdea"],
                evidence_guidance=True,
            )
            verify_plan(REPO, plan)
            write_execution(folder / "v2", "native_cdea", plan, 0, fixture=True)
            arm_record(folder / "v2", case, "native_cdea", plan, allow_fixture=True)
        followed = b
        # Branch separately at the first actual offer. Use only model-facing actions,
        # re-evaluate after each tool, and never attribute these actions to a real model.
        branch = next((e[0] for e in b["events"] if e[3] == "offer"), None)
        if branch:
            followed, seq = replay(rec, folder / "follow", True, branch)
            need(
                followed["extra"] and all(trial[j]["prompt"] == seq[j]["prompt"] for j in range(branch)),
                "Different fork point",
            )
        diff = sum(x["prompt"] != y["prompt"] for x, y in zip(base, trial))
        rows.append(
            dict(
                id=i,
                v1=a["events"],
                v2=b["events"],
                diff=diff,
                tools=b["tools"],
                short=b["short"],
                drift=b["drift"],
                scripted=followed["extra"],
                failed=followed["failed_extra"],
                fork=branch,
                unknown=followed["unknown_extra"],
                after=[e for e in followed["events"] if branch and e[0] > branch],
            )
        )
    return rows


def summary(rows):
    return dict(
        n=len(rows),
        tools=sum(r["tools"] for r in rows),
        drift=sum(bool(r["drift"]) for r in rows),
        tool_only=sum(r["short"] for r in rows),
        changed=sum(bool(r["diff"]) for r in rows),
        scripted=sum(len(r["scripted"]) for r in rows),
        failed=sum(r["failed"] for r in rows),
        followed=sum(bool(r["scripted"]) for r in rows),
        unknown=sum(r["unknown"] for r in rows),
        **{
            v: dict(
                traces=sum(bool(r[v]) for r in rows),
                refs=sum(e[2] for r in rows for e in r[v]),
                events=Counter(e[1] for r in rows for e in r[v]),
            )
            for v in ("v1", "v2", "after")
        },
    )


def main():
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        root = Path(d)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root: nullcontext(rt)):
            rows = audit(records, root)
        frozen = digest(dump(rows))
        source = Path(__file__).resolve().parents[2] / "experiments/results/PLACEMENT_SETS.json"
        need(
            digest(source.read_text())
            == "2ad86680cc9a64923f825c2b7b8216f8dd676729d04f4b0ea7a3dfa39aeee101",
            "Changed historical reference",
        )
        past = read(source)["rows"]
        need(len(rows) == len(past) == 139, "Historical count")
        for r, p in zip(rows, past, strict=True):
            need(r["id"] == p["id"] and r["tools"] == p["original"], "Mismatched record")
            r["original_correct"] = p["correct"]
        return dict(
            policy=new.POLICY,
            model_calls=0,
            frozen=frozen,
            rows=rows,
            all=summary(rows),
            correct=summary([r for r in rows if r["original_correct"]]),
            wrong=summary([r for r in rows if not r["original_correct"]]),
        )


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, indent=2))
