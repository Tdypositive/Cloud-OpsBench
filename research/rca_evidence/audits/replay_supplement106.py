"""Offline SDK boundary test. Stop historical replies at the first new observation."""
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from inspect import signature
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import block_models88  # noqa: F401
from replay_priority105 import fixture, REPO, stage, engine, need, sha, replay
from replay99 import play
from cdea_supplement import MARKER

SUBMIT = "Thought: End fixture.\nAction: Submit\nAction Input: " + json.dumps(dict(
    key_evidence_summary="Synthetic termination only",
    top_3_predictions=[dict(rank=i, fault_object="fixture", root_cause="fixture") for i in (1,2,3)]))


def control(rec, ref, path, counts):
    _, plain, old = play(rec, path/"plain")
    info, steps = replay(rec, path/"off", False)
    need(plain == info and not (path/"off/supplement.json").exists(), "Disabled arm changed")
    for name in ("advice.json", "ledger.json", "observations.json", "reviews.json"):
        need(fixture.read(path/"plain"/name) == fixture.read(path/"off"/name), name)
    for a, b, frozen in zip(old, steps, ref["rows"], strict=True):
        need(a["prompt"] == b["prompt"] and sha(b["prompt"]) == frozen["a"], "v3 prompt")
        need(fixture.signature(a) == fixture.signature(b) and
             a["raw_model_output"] == b["raw_model_output"], "v3 native drift")
    counts["controls"] += 1
    counts["requests"] += len(steps)
    counts["control_tools"] += info["tools"]
    return steps


def trial(rec, base, path, mode="normal", branch=None):
    from runtime.core import ToolExecutor
    original = ToolExecutor.execute
    calls, sent, failures = [], [], []
    settings = dict(fixture.SETTINGS)
    if mode == "limit":
        settings["tools"] = branch[1]

    def invoke(executor, name, args):
        calls.append((name, args))
        if mode in ("error", "empty") and len(calls) == branch[1]+1:
            return dict(observation="" if mode == "empty" else None,
                        error="injected failure" if mode == "error" else None, latency=0)
        return original(executor, name, args)

    def respond(**kw):
        i = len(sent)
        msg = kw["messages"][0]["content"]
        sent.append(msg)
        if MARKER in msg or (mode == "limit" and i == branch[0]):
            answer = SUBMIT
            if mode == "resume" and i == branch[0]:
                s = base[i-1]
                answer = ("Thought: Native control probe.\nAction: " + s["action_name"]
                          + "\nAction Input: " + json.dumps(s["action_input"]))
        elif i < len(base) and msg == base[i]["prompt"]:
            answer = base[i]["raw_model_output"]
        else:
            failures.append(i)
            answer = SUBMIT
        return NS(choices=[NS(message=NS(content=answer), finish_reason="stop")],
                  usage=NS(prompt_tokens=10, completion_tokens=5,
                           model_dump=lambda **kw: dict(prompt_tokens=10, completion_tokens=5)),
                  model="fixture", id=str(i))

    case = "boutique/" + "/".join(rec[1])
    with fixture.metadata_canary(REPO/"benchmark"/case) as audit, patch.object(ToolExecutor,"execute",invoke):
        sdk = NS(chat=NS(completions=NS(create=fixture.guarded_completion(respond,audit))))
        result = fixture.execute(REPO,case,path,cdea=True,asrs=False,settings=settings,model="fixture",
                                 temperature=0,qwen=False,sdk=sdk,evidence_guidance=True,
                                 address_guidance=True,gap_lifecycle=True,supplemental_checks=True)
    fixture.verify_isolation(audit)
    def read(name):
        return fixture.read(path/(name+".json"))
    steps = read("trace")["steps"]
    rows, obs, events = read("ledger"), read("observations"), read("supplement")
    need(not failures and result["status"] == "accept" and steps[-1]["action_type"] == "submit"
         and not read("reviews"), "Unexpected divergence or stop")
    need([s["prompt"] for s in steps] == sent and len(sent) == result["model_calls"], "SDK drift")
    need(calls == [(e["tool"],e["args"]) for e in rows] and len(rows) == result["tools"], "Charge")
    need([r["step"] for r in rows] == [f["step"] for f in read("gap_history")["frames"]], "Lifecycle")
    native = [s for s in steps if s["action_type"] == "tool"]
    need([e["native"] for e in events] == [s["step_id"] for s in native], "Unexpected trigger")
    added = [e for e in events if e["charged"]]
    need(len(added) == result["supplemental_reads"] == len(rows)-len(native) <= 1,
         f"Unexpected dispatch in {mode}: {[(e['native'], e['reason']) for e in events]}")
    if mode == "resume":
        need(events[-1]["reason"] == "unchanged_native_receipt", "Repeated native receipt not recognized")
    need([r["step"] for r in rows if r["step"]>0] == [s["step_id"] for s in native], "Native ids")
    cut = added[0]["native"] if added else branch[0] if mode == "limit" else len(base)
    need([fixture.signature(s) for s in steps[:cut]] == [fixture.signature(s) for s in base[:cut]],
         "Lost native action or return")
    for name in ("ledger", "observations", "advice"):
        old = fixture.read(path.parent/"off"/(name+".json"))
        size = cut if name == "advice" else sum(s["action_type"]=="tool" for s in base[:cut])
        need(read(name)[:size] == old[:size], "Modified native prefix: " + name)
    if mode == "limit":
        need(events[-1]["reason"] == "execution_limit" and not added and len(calls)==branch[1] and
             result["budget_blocked_supplements"]==1 and result["budget_blocked_native_attempts"]==0
             and sent[cut]==base[cut]["prompt"], "Limit was treated as evidence")
    if not added:
        need(not any(MARKER in m for m in sent) and mode in ("normal","limit"), "Unexpected prompt")
        return events, None
    event = added[0]
    index = next(i for i,r in enumerate(rows) if r["step"]<0)
    parent, extra = obs[index-1:index+1]
    need(parent["step"]==cut and extra["step"]==event["ref"]==-cut and event["request"]==cut+1,
         "Receipt order")
    msg = sent[cut]
    data = json.loads(msg.split(MARKER)[1].split("\n\n## Output format reminder")[0])
    need(data == [dict(ref=-cut,after_native=cut,tool=extra["tool"],arguments=extra["arguments"],
                       status=extra["status"],error=extra["error"],observation=extra["observation"] or
                       (None if extra["error"] else ""))], "Supplement bytes")
    need(msg.split(MARKER)[0]+fixture.REMINDER == base[cut]["prompt"] and
         "Observation: "+parent["observation"] in msg.split(MARKER)[0], "Missing original observation")
    if mode in ("error","empty"):
        need(not event["resolved"] and event["reason"]==("error" if mode=="error" else "unknown"),
             "False closure")
    if mode == "resume":
        need(len(steps)==cut+2 and rows[-1]["step"]==cut+1 and calls[-1]==calls[index-1]
             and MARKER in sent[-1], "Native control did not resume")
    return events, (cut,index)


def main():
    need(signature(fixture.execute).parameters["supplemental_checks"].default is False, "Default")
    refs = fixture.read(REPO/"research/rca_evidence/experiments/results/STATE_GUIDANCE.json")["traces"]
    counts, reasons, axes = Counter(), Counter(), Counter()
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        root = Path(tmp)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root: nullcontext(rt)):
            for rec, ref in zip(records, refs, strict=True):
                path = root/str(ref["trace"])
                base = control(rec,ref,path,counts)
                if not ref["exact"]:
                    continue
                events, branch = trial(rec,base,path/"on")
                counts["strict"] += 1
                counts["native_tools"] += len(events)
                reasons.update(e["reason"] for e in events)
                counts["symptom_steps"] += sum(s["action_type"]=="internal"
                    for s in base[:branch[0] if branch else len(base)])
                if branch:
                    counts["delivered"] += 1
                    event = events[-1]
                    counts["resolved"] += int(bool(event["resolved"]))
                    axes.update({r["axis"] for r in event["resolved"]})
                    if not counts["probes"]:
                        for mode in ("limit","error","empty","resume"):
                            trial(rec,base,path/mode,mode,branch)
                            counts["probes"] += 1
    print(json.dumps(dict(totals=counts,reasons=reasons,axes=axes),sort_keys=True))
    need(counts["controls"]==139 and counts["requests"]==909 and counts["probes"]==4
         and counts["resolved"] and counts["symptom_steps"] and counts["strict"]>counts["delivered"],
         "Incomplete coverage")


if __name__ == "__main__":
    main()
