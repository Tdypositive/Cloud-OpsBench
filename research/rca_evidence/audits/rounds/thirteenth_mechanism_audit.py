"""Analyze frozen round13 traces and actual recovery triggers, not inferred causes.
No paid model/tool requests; only aggregate and structural identifiers exported.
"""
import argparse
from collections import Counter
from hashlib import sha256
import inspect
import json
from pathlib import Path
import re
import shutil
import sys

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def safe(v):
    return v if isinstance(v,str) and re.fullmatch(r"[A-Za-z0-9_./@-]{1,120}",v) else None

def main(frozen,runs,original,reproduced,published,out):
    sys.path.insert(0,str(frozen/"research/rca_evidence/runtime"))
    import semantic_experiment_guard as guard
    from tenth_native_audit import main as structural
    from eleventh_request_growth import main as request_growth
    from native_main_experiment import ARMS
    out.mkdir(mode=0o700,exist_ok=False)
    for n in ("score.json","report.json","analysis.json","completion-audit.json"):
        assert read(reproduced/n)==read(published/n),n
    aggregate=out.parent/"combined-aggregate"
    aggregate.mkdir()
    for n in ("plan.json","cohort.json","analysis-contract.json"):
        shutil.copyfile(original/n,aggregate/n)
    for n in ("score.json","report.json","analysis.json"):
        shutil.copyfile(published/n,aggregate/n)
    source=inspect.getsource(guard.verify_code_result)
    marker='    checked=validate_response(packet,json.loads(row["text"]))'
    assert source.count(marker)==1
    ns=dict(vars(guard))
    exec(compile(source.replace(marker,'    from semantic_response_normalization import normalize_code_response\n    checked=normalize_code_response(packet,json.loads(row["text"]))'),"<round13-offline-alignment>","exec"),ns)
    old=guard.verify_code_result
    guard.verify_code_result=ns["verify_code_result"]
    try:
        structural(frozen,runs,aggregate,out/"structural.json")
    finally:
        guard.verify_code_result=old
    request_growth(runs,out/"structural.json",out/"request-growth.json")
    rows=read(out/"structural.json")["rows"]
    mechanisms=[]
    for r in rows:
        case,arm=r["case"],r["arm"]
        path=runs/case/arm
        events=read(path/"reviews.json") if arm!="native_baseline" else []
        journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
        entries=[]
        for e,s in zip(events,r["submissions"],strict=True):
            c=e.get("competitive_comparison") or {}
            ca=c.get("assessment") or {}
            d=e.get("semantic_discrimination_result") or {}
            sem=e.get("performance_semantic_shadow") or {}
            k=e.get("diagnostic_obstacle") or {}
            entries.append(dict(s,
                obstacle=safe(k.get("kind")),
                competitive_candidate=safe(c.get("candidate")),
                competitive_verdict=safe(ca.get("comparative_verdict")),
                competitive_revision="competitive_revision" in e,
                semantic_discrimination_offered=bool(e.get("semantic_discrimination_plan")),
                semantic_discrimination_executed=bool(d),
                material_packet_changed=d.get("material_packet_changed"),
                discrimination_read_status=safe(d.get("read_status")),
                semantic_reused=bool(sem.get("reused")),
                strict_followups=len(e.get("strict_followups",[])),
                normalization_edits=[safe(x) for x in sem.get("normalization_edits",[])],
                source_count=sem.get("reviewed_source_count"),
                source_unknown=sem.get("unknown_source_count"),
                semantic_request_round=sem.get("request_round")))
        # Preserve classifications and receipt evidence counts separately.
        row={"case":case,"arm":arm,"JRA":r["metrics"]["JRA"],"status":r["status"],
             "rank1":r["final_predictions"][0] if r["final_predictions"] else None,
             "official_process":{k:r["metrics"][k] for k in ("ECR","MC","EOC")},
             "full_process":{k:r["full_process"][k] for k in ("ECR","MC","EOC")},
             "cost":{"models":r["models"],"tools":r["tools"],"tokens":r["tokens"],
                     "input_tokens":r["input_tokens"],"automatic_reads":r["automatic_reads"],
                     "repeats":r["exact_repeated_receipts"],"invalid":r["native_invalid"],
                     "progress_prompts":r["progress_prompts"],"stall_reads":r["stall_reads"]},
             "format_finishes":dict(Counter(safe(x.get("finish_reason")) or "other" for x in journal)),
             "events":entries}
        mechanisms.append(row)
        print(json.dumps({"round13_mechanism":row},sort_keys=True))
    summary={}
    for a in ARMS:
        group=[r for r in mechanisms if r["arm"]==a]
        es=[e for r in group for e in r["events"]]
        summary[a]={"runs":len(group),"comparison_triggered":sum(bool(e["competitive_candidate"]) for e in es),
                    "competitive_revisions":sum(e["competitive_revision"] for e in es),
                    "directed_discrimination_executed":sum(e["semantic_discrimination_executed"] for e in es),
                    "material_discrimination_changes":sum(e["material_packet_changed"] is True for e in es),
                    "obstacles":dict(Counter(e["obstacle"] for e in es if e["obstacle"])),
                    "full_process_mean":{k:sum(r["full_process"][k] for r in group)/len(group) for k in ("ECR","MC","EOC")}}
    report={"scope":"observed_mechanism_events_not_causal_attribution","published_scores_reproduced":True,
            "completed_runs":len(rows),"new_model_requests":0,"new_tool_calls":0,
            "independent_human_ratings":0,"arms":summary,"rows":mechanisms}
    (out/"mechanism.json").write_text(json.dumps(report,indent=2,sort_keys=True))
    print(json.dumps({"round13_mechanism_summary":summary},sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("frozen","runs","original","reproduced","published","out"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    main(*(getattr(a,k).resolve() for k in ("frozen","runs","original","reproduced","published","out")))
