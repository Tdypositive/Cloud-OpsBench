"""Cross-round fixed-prefix compatibility and CDEA generality audit.

Historical original scores are not recomputed or changed here. Recover
only verified receipts and actual model boundaries. Snapshot probes call
only the selected, registered read on isolated forks. Do not consult
ground-truth labels, invoke models, export raw observations or treat
fixed prefixes as independent diagnoses.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import traceback

from cdea_fixed_prefix_replay import read, replay


def main(root,runs,out,expected):
    sys.path.insert(0,str(root/"research/rca_evidence/runtime"))
    from adapters import engine
    from native_baseline import native_module
    plan=read(runs/"plan.json")
    assignments=[(a["case"],arm) for a in plan["assignments"] for arm in a["arms"]
                 if arm in {"native_cdea","native_cdea_asrs"}]
    assert len(assignments)==len(set(assignments))==expected
    result=[]
    failures=[]
    with engine(root) as runtime:
        native=native_module(root)
        for case,arm in assignments:
            try:
                row={"case":case,"arm":arm,**replay(runs/case/arm,root,case,runtime,native)}
            except Exception as exc:
                # Keep partial coverage visible and omit exception messages
                # because a parser exception can contain a raw receipt.
                failure={"case":case,"arm":arm,"type":type(exc).__name__,
                         "frames":[[Path(f.filename).name,f.name,f.lineno]
                                   for f in traceback.extract_tb(exc.__traceback__)[-5:]]}
                failures.append(failure)
                print(json.dumps({"cross_round_failure":failure},sort_keys=True),flush=True)
                continue
            result.append(row)
            print(json.dumps({"cross_round_row":row},sort_keys=True),flush=True)
    totals={}
    for arm in ("native_cdea","native_cdea_asrs"):
        rows=[r for r in result if r["arm"]==arm]
        counts=Counter()
        for r in rows:
            counts.update(r["model_prefix"]["counts"])
        totals[arm]={"audited_trajectories":len(rows),"counts":dict(counts)}
    category_counts={}
    for category in sorted({c.split("/")[1] for c,_ in assignments}):
        requested=[(c,a) for c,a in assignments if c.split("/")[1]==category]
        rows=[r for r in result if r["case"].split("/")[1]==category]
        counts=Counter()
        for r in rows:
            counts.update(r["model_prefix"]["counts"])
        category_counts[category]={"expected":len(requested),"audited":len(rows),"counts":dict(counts)}
    report={"scope":"historical_fixed_prefix_not_new_diagnosis",
            "expected_trajectories":expected,"audited_trajectories":len(result),
            "complete_prefix_trajectories":sum(r["model_prefix"]["counts"].get("verified_diagnostic_prefixes",0)
                ==r["model_prefix"]["counts"]["expected_diagnostic_prefixes"] for r in result),
            "distinct_cases_audited":len({r["case"] for r in result}),
            "new_model_requests":0,"failures":failures,
            "arms":totals,"categories":category_counts,"rows":result}
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open("x",encoding="utf-8") as f:
        json.dump(report,f,indent=2,sort_keys=True)
    print(json.dumps({"cross_round_summary":{k:v for k,v in report.items() if k!="rows"}},sort_keys=True),flush=True)
    if failures or report["complete_prefix_trajectories"]!=expected:
        raise SystemExit("Incomplete cross-round reconstruction; inspect aggregate failure witnesses")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","runs","out"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--expected",type=int,required=True)
    a=p.parse_args()
    main(a.root.resolve(),a.runs.resolve(),a.out.resolve(),a.expected)
