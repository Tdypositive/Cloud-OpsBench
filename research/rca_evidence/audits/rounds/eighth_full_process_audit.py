"""Supplementary official-process-function audit over actual full receipts.

The official historical scores remain untouched. First reproduce native
MC/EOC/ECR/EE exactly, then apply the very same frozen process function
to the chronological verified ledger (including actual automatic reads).
Do not sort negative automatic references or append them at the end.
Retain failed reads and original observations. No synthetic tool returns,
new submissions, ground-truth use during diagnosis, or model requests.
"""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean
import sys

METRICS=("MC","EOC","ECR","EE")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def audit(frozen,runs,aggregate):
    sys.path.insert(0,str(frozen/"agents/cloudops_skill_agent"))
    from evaluation import process_scores
    from native_independent_evidence import ARMS,observations
    official=read(aggregate/"score.json")
    plan=read(runs/"plan.json")
    scores={(r["case"],r["arm"]):r["metrics"] for r in official["per_case_metrics"]}
    results=[]
    for item in plan["assignments"]:
        case=item["case"]
        _,category,name=case.split("/")
        labels=frozen/"process-label/boutique"/category
        for arm in ARMS:
            path=runs/case/arm
            trace=read(path/"trace.json")
            result=read(path/"result.json")
            native=[s for s in trace["steps"] if s["action_type"]=="tool"]
            verified=observations(path,arm,trace)
            historic=scores[(case,arm)]
            # Preserve the existing evaluator's conditional alert credit,
            # including the effect of the original diagnosis's CA.
            flags={"disable_getalerts_credit":category=="performance" and historic["CA"]<1}
            original=process_scores(labels,name,trace,**flags)
            if any(abs(original[k]-historic[k])>1e-12 for k in METRICS):
                raise ValueError("Native process score not exactly reproduced")
            if arm=="native_baseline":
                full=trace
                auto=0
            else:
                rows=read(path/"observations.json")
                positive=[r for r in rows if r["step"]>0]
                auto=sum(r["step"]<0 for r in rows)
                if [r["step"] for r in positive]!=[s["step_id"] for s in native]:
                    raise ValueError("Chronological native receipt coverage mismatch")
                if len(rows)!=len(verified) or len(rows)!=len(native)+auto:
                    raise ValueError("Full receipt count mismatch")
                if result["tools"]!=len(rows):
                    raise ValueError("Actual charged tool accounting mismatch")
                full={"steps":[{"action_type":"tool","action_name":r["tool"],
                               "action_input":r["arguments"],"observation":r["observation"]}
                              for r in rows]}
            if not auto and full is not trace:
                check=process_scores(labels,name,full,**flags)
                if check!=original:
                    raise ValueError("No-automatic-read score changed")
            complete=process_scores(labels,name,full,**flags)
            results.append({"case":case,"arm":arm,"native_tool_reads":len(native),
                "automatic_reads":auto,"official_native_process":original,
                "supplementary_full_receipt_process":complete,
                "delta":{k:complete[k]-original[k] for k in METRICS}})
    summaries={}
    for arm in ARMS:
        rows=[r for r in results if r["arm"]==arm]
        summaries[arm]={"cases":len(rows),"automatic_reads":sum(r["automatic_reads"] for r in rows)}
        for key in ("official_native_process","supplementary_full_receipt_process","delta"):
            summaries[arm][key]={m:mean(r[key][m] for r in rows) for m in METRICS}
    for row in results:
        print(json.dumps({"full_process_row":row}))
    print(json.dumps({"full_process_audit":{"arms":summaries,"planned":len(results),
        "official_scores_reproduced":True,"historical_scores_modified":False,
        "new_model_requests":0,"new_tool_calls":0,
        "scope":"supplementary_process_function_on_chronological_receipts_not_official_score_or_independent_evidence_sufficiency"}}))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--frozen",type=Path,required=True)
    p.add_argument("--runs",type=Path,required=True)
    p.add_argument("--aggregate",type=Path,required=True)
    a=p.parse_args()
    audit(a.frozen.resolve(),a.runs.resolve(),a.aggregate.resolve())
