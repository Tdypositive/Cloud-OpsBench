"""Retrospective ASRS decision audit, using only completed frozen experiments.

Verify the official score and supplementary process metrics before inspecting
candidate correctness. Labels are used ONLY after the original diagnoses.
Report first/terminal candidate and event counts separately. Repeated events
and repeated cases are not independent observations. Do not infer evidence
sufficiency from correct root labels, or causal effects from cross-arm pairs.
No new model/tool requests and no raw prompt, rationale or label exports.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import traceback

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def main(frozen,runs,aggregate,out,expected):
    sys.path.insert(0,str(frozen/"research/rca_evidence/runtime"))
    sys.path.insert(0,str(frozen/"agents/cloudops_skill_agent"))
    from native_main_experiment import score,ARMS,FLAGS,arm_path
    from hard_pilot_analysis import analyze
    from evaluation import load_ground_truth,prediction_scores
    plan=read(runs/"plan.json")
    assert plan==read(aggregate/"plan.json")
    official=score(frozen,runs)
    assert official==read(aggregate/"score.json")
    assert official["diagnostics"]==read(aggregate/"report.json")
    supplementary=analyze(frozen,runs,official)
    assert supplementary==read(aggregate/"analysis.json")
    keys={(a["case"],arm) for a in plan["assignments"] for arm in a["arms"]}
    metrics={(x["case"],x["arm"]):x["metrics"] for x in official["per_case_metrics"]}
    full={(x["case"],x["arm"]):x["supplementary_full_receipt_process"] for x in supplementary["full_receipt_rows"]}
    assert set(metrics)==set(full)==keys and len(keys)==expected
    summaries={}
    result=[]
    for case,arm in sorted(keys):
        path=arm_path(runs,case,arm)
        state=read(path/"result.json")
        row={"case":case,"arm":arm,"status":state["status"],"JRA":metrics[case,arm]["JRA"],
             "EOC":full[case,arm]["EOC"],"ECR":full[case,arm]["ECR"],"MC":full[case,arm]["MC"],
             "events":[]}
        if FLAGS[arm][1]:
            _,category,name=case.split("/")
            truth=load_ground_truth(frozen/"process-label/boutique"/category,name)
            for e in read(path/"reviews.json"):
                lead=e.get("lead_candidate") or {}
                correct=None
                if all(isinstance(lead.get(k),str) for k in ("fault_object","root_cause")):
                    pred={k:lead[k] for k in ("fault_object","root_cause")}
                    correct=prediction_scores([pred],truth)["JRA"]==1
                decision=e.get("decision")
                if decision not in {"continue","accept","abstain"}:
                    decision="other"
                gate=e.get("asrs_decision") or {}
                row["events"].append({"decision":decision,"candidate_correct":correct,
                    "competition_assessment":bool((e.get("competitive_comparison") or {}).get("candidate")),
                    "directed_discrimination":bool(e.get("semantic_discrimination_result")),
                    "strict_followup_count":len(e.get("strict_followups",[])),
                    "native_continuation":"native_continuation" in e,
                    "conditions":{k:v if v in {"supported","refuted","unknown","conflict","conflicting","contradicted"} else "other"
                        for k,v in (gate.get("conditions",{}).get(gate.get("proposed"),{}) or {}).items() if k in "BMLX"}})
        result.append(row)
        print(json.dumps({"asrs_historical_case":row},sort_keys=True),flush=True)
    def label(v):
        return {True:"correct",False:"incorrect",None:"unscoreable"}[v]
    for arm in ARMS:
        rows=[r for r in result if r["arm"]==arm]
        events=[e for r in rows for e in r["events"]]
        first=Counter()
        transitions=Counter()
        for row in rows:
            seq=row["events"]
            if not seq:
                first["no_review_event"]+=1
                continue
            f,t=seq[0],seq[-1]
            first[label(f["candidate_correct"])]+=1
            transitions[label(f["candidate_correct"])+"->"+label(t["candidate_correct"])+":"+row["status"]]+=1
        summaries[arm]={"runs":len(rows),"correct_final":sum(r["JRA"]==1 for r in rows),
            "first_candidates":dict(first),"first_to_terminal":dict(transitions),
            "events":dict(Counter(label(e["candidate_correct"])+":"+e["decision"] for e in events)),
            "competition_assessments":sum(e["competition_assessment"] for e in events),
            "directed_discriminations":sum(e["directed_discrimination"] for e in events),
            "strict_followups":sum(e["strict_followup_count"] for e in events)}
    paired=Counter()
    by_key={(r["case"],r["arm"]):r for r in result}
    for case in {c for c,a in keys}:
        a,b=by_key[case,"native_cdea"],by_key[case,"native_cdea_asrs"]
        def outcome(r):
            return ("correct" if r["JRA"]==1 else "incorrect") if r["status"]=="accept" else "not_accepted"
        paired[outcome(a)+"->"+outcome(b)]+=1
    report={"scope":"retrospective_candidate_and_decision_association_not_evidence_sufficiency",
            "completed_runs":len(result),"distinct_cases":len({c for c,a in keys}),
            "score_exactly_reproduced":True,"analysis_exactly_reproduced":True,
            "new_model_requests":0,"new_tool_calls":0,"arms":summaries,
            "cdea_to_combined_outcomes":dict(paired),"rows":result}
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,sort_keys=True))
    print(json.dumps({"asrs_historical_summary":{k:v for k,v in report.items() if k!="rows"}},sort_keys=True),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("frozen","runs","aggregate","out"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--expected",type=int,required=True)
    a=p.parse_args()
    try:
        main(a.frozen.resolve(),a.runs.resolve(),a.aggregate.resolve(),a.out.resolve(),a.expected)
    except Exception as exc:
        traceback.print_tb(exc.__traceback__)
        sys.exit("ASRS historical audit failed: "+type(exc).__name__)
