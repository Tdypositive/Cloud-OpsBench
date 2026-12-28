"""Compare full request histories, logging no prompts, names, arguments or labels."""
from collections import Counter
from unittest.mock import patch
import json

import adaptive_intervention as control
from types import SimpleNamespace as NS
from advisor_plan import admit_read_batch
from asrs_snapshot import evaluate_snapshot
from evidence_ledger import EvidenceLedger
from asrs_code_defect import listed_source_inquiries
from cdea_diagnostic_goals import relevant_listed_sources, local_code_effect_scopes
from performance_code_scope import ledger_source_scope
from native_progress import NativeProgress
from question_value import observe, changed_histories
from semantic_fact_shadow import SemanticShadow


def shadow(agent, row, attempted, trials):
    ledger = agent.ledger
    if not ledger.entries:
        return
    last = ledger.entries[-1]
    if (last["step"] <= 0 or last["status"] != "observed" or last["error"]
            or not row["ordinary"] or row["progress"]):
        return
    app = last["args"].get("app_name")
    if not app:
        return
    batches = listed_source_inquiries(ledger)
    kept = relevant_listed_sources(ledger, batches)
    def offered(options):
        return sum(o["arguments"].get("app_name") == app for group in options for o in group)
    row["listing"] = [offered(batches), offered(kept), app in local_code_effect_scopes(ledger),
                      bool(local_code_effect_scopes(ledger)), ledger_source_scope(ledger,app)["status"]]
    for candidate, info in ledger.evaluated:
        h = candidate.identity
        cause, obj = h.split("@",1)
        if (obj != "app/"+app or "B" not in info.get("next_check_obligations",[])
                or ledger.state["V"][h]["B"] != "unknown"):
            continue
        for offer in info.get("next_checks",[]):
            admitted, rejected = admit_read_batch([offer],ledger,agent.registry)
            if rejected or len(admitted) != 1:
                continue
            (sig, (check, refs)), = admitted.items()
            row["offered"].add(check.tool)
            if sig in attempted:
                continue
            attempted.add(sig)
            raw = agent.registry[check.tool]._run(**check.arguments)
            trial = EvidenceLedger(ledger.namespace)
            for step in ledger.steps:
                trial.append(step)
            ref = min([0]+[s.step_id for s in trial.steps])-1
            trial.append(NS(step_id=ref, action_name=check.tool, action_input=check.arguments,
                            observation=raw if isinstance(raw,str) else json.dumps(raw), error=None))
            _, outcome = evaluate_snapshot(trial,dict(root_cause=cause,fault_object=obj),
                                           ledger.component,ledger.rules,observable=True)
            finding = outcome["conditions"]["B"]
            witnessed = finding["verdict"] == "supported" and ref in finding["positive"]
            trials[check.tool+"_"+("bound" if witnessed else "unresolved")] += 1
            row["tested"].append((check.tool, witnessed))
            for k in "MLX":
                trials["other_axis_changes"] += outcome["conditions"][k]["verdict"] != ledger.state["V"][h][k]


def collect(*args):
    frames = []
    attempted, trials = set(), Counter()
    ordinary = control.run_ordinary_acquisition
    capture = SemanticShadow.capture
    progress = NativeProgress.update
    agent = None
    count = 0

    def trace(acquisition, history, remaining, decision):
        nonlocal agent
        agent = acquisition
        frames.append(dict(native=history[-1].action_name if history else "initial",
                           mode=decision["reason"], ordinary=decision["mode"]!="yield",
                           offered=set(), tested=[], progress=[], events=[]))
        return ordinary(acquisition, history, remaining, decision)

    def update(self, *a, **kw):
        result = progress(self, *a, **kw)
        if result:
            frames[-1]["progress"].append(result)
        return result

    def view(self, step_id, prompt, ledger, *a, **kw):
        nonlocal count
        assert agent.ledger is ledger
        row = frames[-1]
        for r in agent.records[count:]:
            read = r.get("read") or {}
            receipt = read.get("receipt") or {}
            row["events"].append((r.get("trigger","ordinary"), r.get("status"), receipt.get("tool")))
        count = len(agent.records)
        row["open"] = {c.identity for c, info in ledger.evaluated
                       if "B" in info.get("next_check_obligations", [])}
        row["bound"] = {h for h, v in ledger.state["V"].items() if v["B"] == "supported"}
        row["present"] = set(ledger.state["V"])
        shadow(agent, row, attempted, trials)
        row["offered"] = sorted(row["offered"])
        return capture(self, step_id, prompt, ledger, *a, **kw)

    with patch.object(control,"run_ordinary_acquisition",trace), patch.object(
            NativeProgress,"update",update), patch.object(SemanticShadow,"capture",view):
        # observe also instruments capture, delegating to the method installed above.
        prompts, _, frozen, snapshots = observe(*args)
    assert len(frames) == len(prompts)
    print("CHECK", "on" if args[2] else "off", json.dumps(trials))
    return frames, frozen, snapshots


def actions(snapshots):
    return Counter((s.action_name,json.dumps(s.action_input,sort_keys=True),s.observation)
                   for s in snapshots[-1][1] if s.step_id < 0)


def main():
    totals = Counter()
    for case, journal, on, off in changed_histories():
        left, frozen, a = collect(case,journal,True,on)
        right, _, b = collect(case,journal,False,off)
        x, y = actions(a), actions(b)
        for arm, delta in (("on",x-y),("off",y-x)):
            for (tool, _, _), n in delta.items():
                totals[arm+"_"+tool] += n
        for arm, own, other in (("on",left,right),("off",right,left)):
            def bound(rows):
                return set(frozen[2]).intersection(set().union(*(r["bound"] for r in rows)))
            extra = bound(own) - bound(other)
            if not extra:
                continue
            totals[arm+"_exclusive_candidates"] += len(extra)
            for i, (l,r) in enumerate(zip(left,right,strict=True)):
                def summary(item):
                    return {**{k:len(item[k]&extra) for k in ("open","present","bound")},
                            **{k:item[k] for k in ("native","mode","progress","events","offered","tested")}}
                if "listing" in l or "listing" in r:
                    print("CHECK listing", i, l.get("listing"), r.get("listing"))
                print("PATH", i, json.dumps([summary(l),summary(r)], separators=(",",":")))
    print("PATH totals", json.dumps(totals, sort_keys=True))
    assert totals["off_exclusive_candidates"] == 2


if __name__ == "__main__":
    main()
