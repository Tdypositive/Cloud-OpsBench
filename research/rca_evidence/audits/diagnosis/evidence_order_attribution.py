"""Post-run evidence-order attribution using the unchanged official scorer.

Evaluation annotations are only read in this separate offline audit.
No runtime controller is imported or supplied annotation contents. Report
ordinal milestone IDs and tool names, not annotation text or answer labels.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from cdea_fixed_prefix_replay import read,verified_receipts

def main(root,runs,aggregate,out,round_no):
    sys.path.insert(0,str(root/"agents/cloudops_skill_agent"))
    from evaluation import load_process_annotation,agent_trajectory,process_scores
    from evaluation_utils.evaluator import evaluate_trajectory,_match_milestone_hits
    plan=read(runs/"plan.json")
    assert plan==read(aggregate/"plan.json")
    official=read(aggregate/"score.json")
    analysis=read(aggregate/"analysis.json")
    assert official["diagnostics"]["plan_id"]==analysis["plan_id"]==plan["plan_id"]
    metrics={(r["case"],r["arm"]):r["metrics"] for r in official["per_case_metrics"]}
    supplement={(r["case"],r["arm"]):r["supplementary_full_receipt_process"] for r in analysis["full_receipt_rows"]}
    rows=[]
    for (case,arm),m in sorted(metrics.items()):
        path=runs/case/arm
        result=read(path/"result.json")
        trace=read(path/"trace.json")
        _,category,name=case.split("/")
        labels=root/"process-label/boutique"/category
        flags={"disable_getalerts_credit":category=="performance" and m["CA"]<1}
        native=process_scores(labels,name,trace,**flags)
        assert all(abs(v-m[k])<1e-12 for k,v in native.items())
        if arm=="native_baseline":
            full=trace
            refs=[s["step_id"] for s in trace["steps"] if s.get("action_type")=="tool" and s.get("action_name")]
        else:
            _,obs=verified_receipts(path)
            acquired=[r for r in obs if r["error"]!="Shared tool budget exhausted"]
            assert len(acquired)==result["tools"]
            refs=[r["step"] for r in acquired]
            full={"steps":[{"action_type":"tool","action_name":r["tool"],"action_input":r["arguments"],
                            "observation":r["observation"],"error":r["error"]} for r in acquired]}
        scores=process_scores(labels,name,full,**flags)
        assert scores==supplement[case,arm]
        annotation=load_process_annotation(labels,name,**flags)
        trajectory=agent_trajectory(full)
        assert len(trajectory)==len(refs)
        verified=evaluate_trajectory(annotation,trajectory)
        assert verified.evidence_order_coverage==scores["EOC"] and verified.milestone_coverage==scores["MC"]
        aliases={m.milestone_id:i+1 for i,m in enumerate(annotation.milestones)}
        gaps=[]
        for milestone in annotation.milestones:
            mid=milestone.milestone_id
            if mid not in verified.established or mid in verified.ordered:
                continue
            hits=_match_milestone_hits(milestone,trajectory)
            prereqs=[a for a,b in annotation.dependency_edges if b==mid]
            assert hits and prereqs
            ungrounded=[a for a in prereqs if a not in verified.ordered]
            absent=[a for a in prereqs if a not in verified.established]
            if absent:
                reason="prerequisite_not_observed"
            elif ungrounded:
                reason="prerequisite_not_order_grounded"
            else:
                assert max(h.step_index for h in hits)<max(verified.ordered[a].step_index for a in prereqs)
                reason="all_matching_reads_precede_order_grounded_prerequisite"
            gaps.append({"milestone":aliases[mid],"reason":reason,
                         "matching_receipts":[{"index":h.step_index+1,"ref":refs[h.step_index],"tool":h.tool_name} for h in hits],
                         "prerequisites":[{"milestone":aliases[a],
                             "established_index":verified.established[a].step_index+1 if a in verified.established else None,
                             "ordered_index":verified.ordered[a].step_index+1 if a in verified.ordered else None,
                             "tool":verified.established[a].tool_name if a in verified.established else None} for a in prereqs]})
        row={"round":round_no,"case":case,"arm":arm,"full_mc":scores["MC"],"full_eoc":scores["EOC"],
             "full_ecr":scores["ECR"],"native_eoc":native["EOC"],"native_jra":m["JRA"],
             "established":len(verified.established),"ordered":len(verified.ordered),"milestones":len(annotation.milestones),
             "order_gaps":gaps,"exact_score_reproduced":True}
        rows.append(row)
        print(json.dumps({"eoc_attribution":row},sort_keys=True),flush=True)
    assert len(rows)==12
    summary={"round":round_no,"diagnoses":len(rows),"score_reproduced":True,
             "new_model_requests":0,"new_tool_calls":0,"historical_scores_changed":False,
             "gap_reasons":dict(Counter(g["reason"] for r in rows for g in r["order_gaps"]))}
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps({"summary":summary,"rows":rows},indent=2,sort_keys=True))
    print(json.dumps({"eoc_attribution_summary":summary},sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","runs","aggregate","out"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--round",type=int,required=True)
    a=p.parse_args()
    main(a.root.resolve(),a.runs.resolve(),a.aggregate.resolve(),a.out,a.round)
