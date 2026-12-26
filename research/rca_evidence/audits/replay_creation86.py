"""Fixed native development prefixes, scripted tool continuations and delayed scoring."""
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import cdea_gap_guidance as guidance
from cdea_quiet_placement import PlacementLedger
from cdea_actions import validated_arguments
from creation_purpose86 import plan, profile
from diagnostic_isolation_probe import metadata_canary
from object_trajectory import REPO, stage, engine, need, read
from purpose85 import target, proposal, evidence
from replay_purpose85 import checked_native, first_submit, signature

MODES = ("prefix","current","coverage","handoff","contrast","combined")


def continuation(rt, registry, ns, prefix, start, mode):
    from runtime.core import ToolExecutor
    ex = ToolExecutor(registry)
    ledger = PlacementLedger(ns,rt.component,rt.component.load_rules())
    for step in prefix:
        if step["action_type"]=="tool":
            ledger.append(NS(**step))
    rows,reason = guidance.frontier(ledger,registry)
    need(reason=="offer" and rows==start,"Different first action")
    service, = [r["check"] for r in rows if r["goals"]==["service_impact"]]
    name,labels = target(ledger,service)
    initial = profile(ledger)
    seen,steps,history = set(),[],[]
    def execute(role,wire):
        tool,args = wire["tool"],wire["arguments"]
        canonical = validated_arguments(tool,args,registry,ns)
        need(canonical is not None and any(e["step"]==wire["basis"] and e["status"]=="observed"
             and not e.get("error") for e in ledger.entries),"Unbound proposal")
        key = guidance.identity(tool,canonical)
        need(key not in seen,"Repeated scripted query")
        seen.add(key)
        result = ex.execute(tool,args)
        step = dict(step_id=len(prefix)+len(steps)+1, action_type="tool", action_name=tool,
                    action_input=args, observation=result["observation"],error=result["error"])
        steps.append(step)
        ledger.append(NS(**step))
        status = ledger.entries[-1]["status"]
        history.append((role,status,profile(ledger)))
        return status=="observed"

    while mode!="prefix":
        next_read = plan(ledger,registry,rows,reason,investigate_impact=mode in {"current","coverage","combined"},
                         check_rival=mode in {"contrast","combined"})
        if not next_read:
            break
        role,wire = next_read
        if role=="original" and wire==service:
            if mode=="coverage":
                before = evidence(ledger,labels)
                if before["tables"] and before["unresolved"]:
                    pre = proposal(ledger,registry,wire,"coverage",after_list=True)
                    if pre and execute("selectors",pre):
                        now = evidence(ledger,labels)
                        if now["paired"] and now["eligible"]==now["paired"] and not now["unresolved"]:
                            break
            ok = execute("endpoints",wire)
            if ok and mode=="coverage":
                extra = proposal(ledger,registry,wire,"coverage",after_list=True)
                if extra:
                    execute("selectors",extra)
            break
        if not execute("quota_list" if role=="original" else role,wire):
            break
        rows,reason = guidance.frontier(ledger,registry)
    final = profile(ledger)
    need(final["flags"]==initial["flags"],"Unanticipated BMLX change")
    facts = evidence(ledger,labels)
    return dict(initial=initial,final=final,steps=steps,history=history,explicit=facts["empty"],
                matched=facts["paired"],workload=name)


def score(results):
    from evaluation import (load_ground_truth, prediction_scores, evaluate_trajectory,
                            agent_trajectory, load_process_annotation)
    counts = Counter()
    totals = {mode:Counter(account_identity=0,current_named_quota=0,quota_list=0,endpoints=0,selectors=0) for mode in MODES}
    paired = {mode:Counter() for mode in MODES}
    by_case = {}
    mixed = {}
    for case,prefix,draft,branches in results:
        root = REPO/"process-label/boutique"/case[0]
        gt = load_ground_truth(root,case[1])
        annotation = load_process_annotation(root,case[1])
        first = branches["prefix"]["initial"]
        for mode,branch in branches.items():
            need(all(f["flags"]==first["flags"] for _,_,f in branch["history"]), "Transient verdict delta")
        need(len(first["linked"])==1,"Incomplete local linkage")
        cause,obj = first["linked"][0].split("@",1)
        hit = bool(prediction_scores([dict(root_cause=cause,fault_object=obj)],gt)["JRA"])
        correct = bool(prediction_scores(draft,gt)["JRA"])
        n = len(first["mechanisms"])
        counts.update(traces=1, historical_first_correct=int(correct),linked_pair_correct=int(hit),
                      singleton_BM=int(n==1),multiple_BM=int(n>1),sole_BML=1,
                      ordered_pair=int(first["ordered_pair"]),strict_X=int(first["strict"]))
        counts[cause] += 1
        by_case.setdefault(case,[]).append((correct,hit,n,first["ordered_pair"]))
        base = branches["current"]
        def process(item):
            return evaluate_trajectory(annotation,agent_trajectory(dict(steps=prefix+item["steps"])))
        reference = process(base)
        for mode,item in branches.items():
            out = process(item)
            final = item["final"]
            hist = item["history"]
            totals[mode].update(steps=len(hist),process_complete=int(out.process_complete),
                                milestone_sum=out.milestone_coverage,
                                explicit_empty=int(bool(item["explicit"])),matched_empty=int(bool(item["matched"])),
                                relation_changed=int(first["relations"]!=final["relations"]),
                                historical=int("historical" in final["relations"].values()),
                                bounded=int(final["bounded"]),strict_X=int(final["strict"]),
                                unverifiable=sum(status!="observed" for _,status,_ in hist))
            totals[mode].update(role for role,_,_ in hist)
            paired[mode].update(earlier=int(len(hist)<len(base["history"])),later=int(len(hist)>len(base["history"])),
                                lost_empty_rows=len(base["explicit"]-item["explicit"]),
                                lost_matched=len(base["matched"]-item["matched"]),
                                lost_milestones=len(set(reference.established)-set(out.established)),
                                gained_milestones=len(set(out.established)-set(reference.established)),
                                process_regressions=int(reference.process_complete and not out.process_complete),
                                process_gains=int(out.process_complete and not reference.process_complete))
            if first["ordered_pair"]:
                need(mode not in mixed,"Mixed panel changed")
                mixed[mode]=[dict(role=r,status=s, historical="historical" in f["relations"].values(),
                                  bounded=f["bounded"],strict=f["strict"]) for r,s,f in hist]
    for out in totals.values():
        out["mean_milestone_coverage"]=round(out.pop("milestone_sum")/len(results),6)
    counts.update(cases=len(by_case),all_first_correct_cases=sum(all(t[0] for t in v) for v in by_case.values()),
                  multiple_BM_cases=sum(any(t[2]>1 for t in v) for v in by_case.values()))
    return dict(panel=counts,scripted=totals,vs_current=paired,ordered_trace=mixed)


def main():
    if not __debug__:
        raise RuntimeError("Keep assertions enabled")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _,records = stage(root)
        results,seen,offers = [],set(),0
        with engine(REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            from runtime.core import OutputParser
            from tools.cloudops import create_k8s_tools,build_tool_registry
            for i,rec in enumerate(records):
                (path,case,n,draft,_,_),rid = first_submit(rec,OutputParser())
                need(rid not in seen,"Duplicate answer")
                seen.add(rid)
                trace = read(path)
                saved = trace["steps"][:n]
                key = "boutique/"+"/".join(case)
                steps,advice,cuts = checked_native(key,saved,root/str(i))
                active = [r for r in advice if r["reason"]=="offer" and r["request"]-1 not in cuts]
                if not active:
                    continue
                offers += 1
                row, = active
                if not any(p["goals"]==["service_impact"] for p in row["frontier"]):
                    continue
                need(all(signature(a)==signature(b) for a,b in zip(saved[:-1],steps[:-1],strict=True)),
                     "Unaligned offer")
                prefix = steps[:row["request"]-1]
                location = REPO/"benchmark"/key
                with metadata_canary(location) as guard:
                    reg = build_tool_registry(create_k8s_tools(str(location),system="boutique",fault_category=case[0]))
                    branches = {mode:continuation(rt,reg,trace["metadata"]["namespace"],prefix,row["frontier"],mode)
                                for mode in MODES}
                need(not guard["label_read_attempts"],"Early scoring access")
                need(all(b["initial"]==branches["prefix"]["final"] for b in branches.values()),"Prefix drift")
                results.append((case,prefix,draft,branches))
            need(len(seen)==139 and offers==25 and len(results)==12 and len({r[0] for r in results})==6,
                 "Different development group")
            # All tool choices and branches are frozen before loading process and answer labels.
            from controls86 import controls
            fixtures = [(case,branches) for case,_,_,branches in results if branches["prefix"]["initial"]["ordered_pair"]]
            need(len(fixtures)==1,"Expected a single mixed fixture")
            fixture_case=fixtures[0][0]
            fixture_prefix, = [p for case,p,d,b in results if case==fixture_case and b["prefix"]["initial"]["ordered_pair"]]
            synthetic = controls(rt,fixture_prefix,fixtures[0][1]["contrast"]["steps"])
            summary = score(results)
            summary["synthetic"] = synthetic
        return dict(histories=len(seen),offer_traces=offers,paid_calls=0,**summary)


if __name__=="__main__":
    with redirect_stdout(StringIO()):
        report = main()
    print(json.dumps(report,indent=2,sort_keys=True))
