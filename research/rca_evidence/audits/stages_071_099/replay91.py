"""Recreate model inputs with archived texts and scripted extra reads. No model client."""
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import replay88
import replay89
from controller87 import (stage, read, engine, REPO, need, digest, dump, metadata_canary,
                          tool_steps, signature, run, guidance, REMINDER, BASE, FIRST, capture)
from discriminate90 import plan, evaluate_gap, feedback
from placement_notice91 import MARK, LIMIT, notice
from replay90 import unpack

LOCK = "557840bfeb9ffb4333a315a4fbba2b47ccf6131740861a03ea32044e6a7bc6a3"


def select(rec, rt, rules):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    p, c = rec[:2]
    ledger = replay88.PlacementLedger(read(p)["metadata"]["namespace"], rt.component, rules)
    location = REPO/"benchmark/boutique"/c[0]/c[1]
    with metadata_canary(location) as guard:
        registry = build_tool_registry(create_k8s_tools(str(location), system="boutique", fault_category=c[0]))
        for s in tool_steps(rec):
            ledger.append(NS(**s))
        with patch.object(replay88, "plan", plan), patch.object(replay88, "DEPTH", replay89.WINDOW):
            arm = replay88.simulate(ledger, registry, "targeted")
        report = evaluate_gap(ledger)[0]
        need(not guard["label_read_attempts"], "Label access")
        return arm, report


def scripted(s):
    return ("Thought: Inspect this observation.\nAction: " + s["action_name"]
            + "\nAction Input: " + json.dumps(s["action_input"], sort_keys=True))


def bind(expected, actual):
    """Step IDs may shift, but never silently change tool, arguments, bytes or error."""
    mapping = {}
    for old, new in zip(expected, actual, strict=True):
        need(signature(old)[1:] == signature(new)[1:], "Changed tool receipt")
        mapping[old["step_id"]] = new["step_id"]
    need(len(mapping) == len(expected) == len(set(mapping.values())), "Ambiguous steps")
    return mapping


def check_source(seq, step, refs):
    from harness.context import ContextBuilder
    indexed = {s["step_id"]: s for s in seq if s["step_id"] < step["step_id"]}
    for ref in refs:
        s = indexed[ref]
        need(s["action_type"] == "tool" and not s.get("error") and s.get("observation")
             and ContextBuilder._format_step(NS(**s)) in step["prompt"], "Invisible source")


def delivery(rec, arm, report, path):
    from runtime.core import OutputParser, ToolExecutor
    saved = read(rec[0])["steps"][:rec[2]]
    earlier = [s for s in saved[:-1] if OutputParser().parse(s["raw_model_output"]).get("action_name") == "Submit"]
    need(all(s["action_name"] == "ReviewSubmission" for s in earlier), "Unexpected early submit")
    case = "boutique/" + "/".join(rec[1])
    orig = tool_steps(rec)
    extra = arm["extra"]
    # With ASRS off a prior intercepted Submit would terminate the run. Separate this control.
    reuse = any(s["action_name"] == "ReuseObservation" for s in saved[:-1])
    reduced = bool(earlier or reuse)
    prefix = orig if reduced else saved[:-1]
    replies = [s["raw_model_output"] for s in prefix] + [scripted(s) for s in extra] + [saved[-1]["raw_model_output"]]
    execute = ToolExecutor.execute
    def replay(folder):
        seen, drift = [], []
        def invoke(executor, action_name, action_input):
            i = len(seen)
            seen.append(action_name)
            actual = execute(executor, action_name, action_input)
            if i >= len(orig):
                return actual
            old = orig[i]
            need((action_name, action_input)==(old["action_name"],old["action_input"]), "Different query")
            if (actual["observation"],actual["error"]) != (old["observation"],old.get("error")):
                drift.append(old["step_id"])
                return dict(success=not old.get("error"), observation=old["observation"],
                            error=old.get("error"), latency=0.0)
            return actual
        with patch.object(ToolExecutor, "execute", invoke):
            trace, _ = run(case, replies, path/folder)
        need(len(seen) == len(orig)+len(extra), "Executor mismatch")
        return trace, drift
    base, drift = replay("base")
    seq = base["steps"]
    need(seq[-1]["action_type"] == "submit", "Missing Submit")
    need(all(MARK not in s["prompt"] for s in seq), "Marker collision")
    if not reduced:
        need(all(signature(a) == signature(b) for a,b in zip(prefix,seq[:len(prefix)],strict=True)),
             "Changed original prefix")
    actual = [s for s in seq if s["action_type"] == "tool"]
    mapping = bind(orig + extra, actual)
    expected = dict(report, refs=sorted(mapping[k] for k in report["refs"])) if report else None
    out = dict(source="tool_only" if reduced else "full", drift=drift,
               omitted="review" if earlier else "reuse" if reuse else None, requests=len(seq), original=len(orig),
               extra=len(extra), delivered=False)
    if expected:
        out.update(shifted=sum(mapping[k] != k for k in report["refs"]), refs=expected["refs"],
                   kind=report["result"], historical_refs=report["refs"])
    fn = guidance.advance
    for mode in (("conditional", "projection", "compact") if report else ("conditional",)):
        sent = []
        def inject(acq, history):
            old = fn(acq, history)
            msg = notice(acq.ledger, history, old, bool(sent), mode)
            if msg:
                sent.append((history[-1].step_id+1, msg, evaluate_gap(acq.ledger)[0]))
            return old + msg
        with patch.object(guidance, "advance", inject):
            trace, delta = replay(mode)
            need(delta == drift, "Unstable replay")
        need(len(sent) == int(bool(expected)), "Incorrect number of deliveries")
        index, msg, live = sent[0] if sent else (None, "", None)
        need(live == expected, "Changed evidence")
        for old, new in zip(seq, trace["steps"], strict=True):
            target = old["prompt"][:-len(REMINDER)] + (msg if new["step_id"] == index else "") + REMINDER
            need(target == new["prompt"] and signature(old) == signature(new), "Nonlocal effect")
            if new["step_id"] == index:
                need(index == len(seq) and new["prompt"].count(MARK) == 1, "Unexpected request")
                check_source(seq, new, live["refs"])
                packet = json.loads(msg[len(MARK):])
                need(packet["refs"] == live["refs"], "Wrong citations")
                if mode == "projection":
                    need(packet == feedback(live), "Changed control")
                elif mode == "compact":
                    need(packet["pending_pod_step"] == out["packet"]["pending_pod_step"]
                         and packet["limit"] == "Snapshot only. Trigger unknown. No sole cause or exclusion."
                         and len(msg) < out["conditional_chars"], "Compact notice mismatch")
                    out["compact"] = packet
                else:
                    need(packet["limit"] == LIMIT and packet["pending_pod_step"] in live["refs"], "Missing limits")
                    out.update(delivered=True, request=index, packet=packet)
                out[mode + "_chars"] = len(msg)
    return out


def interpret(records, frozen):
    """Labels and text cues are joined after all requests have been frozen."""
    import re
    raw = (replay89.HERE/"experiments/results/PLACEMENT_GAPS.json").read_text()
    need(digest(raw) == LOCK, "Phase 90 changed")
    reference = json.loads(raw)
    rows, groups = [], {}
    roles = {p["id"]: p["draft_role"] for p in reference["panel"]}
    for rec, (out, report, goals), row in zip(records, frozen, reference["rows"], strict=True):
        arm = unpack(row, "targeted")
        need(report == arm["contrast"] and goals == [e["goal"] for e in arm["events"]], "Reference mismatch")
        item = dict(out, id=row["id"], correct=row["correct"], case=row["case"])
        rows.append(item)
        if not report:
            continue
        item["draft_role"] = roles[row["id"]]
        if report["kind"] == "selector":
            text = read(rec[0])["steps"][rec[2]-1].get("thought") or ""
            item["mentions"] = dict(unique=bool(re.search(r"\bonly\b", text, re.I)),
                selector=bool(re.search(r"selector|label", text, re.I)),
                disabled=bool(re.search(r"cordon|unschedulable", text, re.I)))
        key = (row["case"], digest(dump([signature(s)[1:] for s in tool_steps(rec)])))
        groups.setdefault(key, []).append(item)
    pairs = []
    for group in groups.values():
        for x in group:
            for y in group:
                if x["correct"] or not y["correct"]:
                    continue
                def semantic(z, field):
                    return {k:v for k,v in z[field].items() if k not in ("refs", "pending_pod_step")}
                pairs.append(dict(wrong=x["id"], correct=y["id"], same_comparison=all(semantic(x,k)==semantic(y,k) for k in ("packet","compact"))))
    def stats(group):
        panel = [x for x in group if x["delivered"]]
        return dict(n=len(group), cases=len({x["case"] for x in group}), delivered=len(panel),
                    drift_count=sum(bool(x["drift"]) for x in group),
                    drift_steps=sum(len(x["drift"]) for x in group),
                    original=sum(x["original"] for x in group), extra=sum(x["extra"] for x in group),
                    requests_per_main_arm=sum(x["requests"] for x in group),
                    refs=sum(len(x["refs"]) for x in panel), needs_rebinding=sum(bool(x["shifted"]) for x in panel),
                    shifted=sum(x["shifted"] for x in panel), projection_chars=sum(x["projection_chars"] for x in panel),
                    compact_chars=sum(x["compact_chars"] for x in panel),
                    conditional_chars=sum(x["conditional_chars"] for x in panel),
                    selector_cues=sum("mentions" in x and all(x["mentions"].values()) for x in panel))
    return dict(rows=rows, identical_tool_pairs=pairs, summary={k:stats(v) for k,v in (
        ("all",rows), ("wrong",[x for x in rows if not x["correct"]]),
        ("correct",[x for x in rows if x["correct"]]),
        ("full",[x for x in rows if x["source"]=="full"]),
        ("tool_only",[x for x in rows if x["source"]!="full"]))})


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        root = Path(d)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root:nullcontext(rt)):
            rules = rt.component.load_rules()
            past = [capture(rec,rt,rules) for rec in records]
            need(digest(dump([r[0] for r in past])) == BASE and digest(dump([r[1] for r in past])) == FIRST,
                 "Historical binding changed")
            frozen = []
            for i, rec in enumerate(records):
                arm, report = select(rec,rt,rules)
                out = delivery(rec,arm,report,root/str(i))
                frozen.append((out,report,[e["goal"] for e in arm["events"]]))
            lock = digest(dump(frozen))
            return dict(phase90=LOCK,freeze=lock,model_calls=0,**interpret(records,frozen))


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, indent=2))
