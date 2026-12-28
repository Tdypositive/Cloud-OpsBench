"""Round-14 original-archive structural, cost and acquisition mechanism audit.

Reproduce the published score with the frozen scorer before interpreting
the traces. Do not replay the model, issue tool calls or modify evidence.
Export controlled event categories, numeric usage and receipt provenance
counts only. A triggered mechanism is not causal attribution.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import traceback

from cdea_fixed_prefix_replay import read, verified_receipts, request_audit
from tenth_native_audit import main as structural
from eleventh_request_growth import main as request_growth


def safe(value):
    return value if isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9_./@-]{1,120}",value) else None


def main(frozen,runs,aggregate,out):
    out.mkdir(parents=True,exist_ok=False)
    structural(frozen,runs,aggregate,out/"structural.json")
    request_growth(runs,out/"structural.json",out/"request-growth.json")
    rows=read(out/"structural.json")["rows"]
    growth={(r["case"],r["arm"]):r for r in read(out/"request-growth.json")["rows"]}
    result=[]
    for row in rows:
        case,arm=row["case"],row["arm"]
        path=runs/case/arm
        journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
        events=read(path/"reviews.json") if arm!="native_baseline" else []
        advice=read(path/"advice.json") if arm!="native_baseline" else []
        trigger_counts=Counter()
        acquisitions=[]
        context={}
        if arm in {"native_cdea","native_cdea_asrs"}:
            entries,observations=verified_receipts(path)
            by_ref={e["step"]:e for e in entries}
            positions={e["step"]:i for i,e in enumerate(entries)}
            context=request_audit(path,entries,observations)
            for record in advice:
                trigger=safe(record.get("trigger")) or "ordinary_native_observation"
                trigger_counts[trigger+":records"]+=1
                read_result=record.get("read") or {}
                receipt=read_result.get("receipt")
                if read_result.get("status")!="read" or not receipt:
                    continue
                ref=receipt["step"]
                assert by_ref[ref]==receipt and ref<0
                prior=entries[:positions[ref]]
                basis=record.get("selected_basis") or {}
                declared=basis.get("basis_refs") or []
                actual_basis=bool(declared) and all(r in by_ref and positions[r]<positions[ref]
                    and by_ref[r]["status"]=="observed" and not by_ref[r].get("error") for r in declared)
                observed=receipt["status"]=="observed" and not receipt.get("error")
                novel=observed and not any(e["status"]=="observed" and e["tool"]==receipt["tool"]
                    and e["args"]==receipt["args"] and e["observation_sha256"]==receipt["observation_sha256"]
                    for e in prior)
                goal=basis.get("comparison_goal") or {}
                dimensions=goal.get("observed_resource_dimensions") or {}
                trigger_counts[trigger+":reads"]+=1
                trigger_counts[trigger+":observed"]+=observed
                trigger_counts[trigger+":novel"]+=novel
                acquisitions.append({"trigger":trigger,"tool":safe(receipt["tool"]),"ref":ref,
                    "observed":observed,"novel_exact_receipt":novel,"prior_observed_basis_verified":actual_basis,
                    "typed_resource_dimensions":sorted(k for k in dimensions if k in {"cpu","memory"}),
                    "preempted_pure_discovery":bool(record.get("preempted_pure_discovery"))})
        review_events=[]
        for event,submission in zip(events,row["submissions"],strict=True):
            sem=event.get("performance_semantic_shadow") or {}
            comparison=event.get("competitive_comparison") or {}
            discrimination=event.get("semantic_discrimination_result") or {}
            obstacle=event.get("diagnostic_obstacle") or {}
            review_events.append(dict(submission,
                obstacle=safe(obstacle.get("kind")),
                semantic_reused=bool(sem.get("reused")),
                semantic_request_round=sem.get("request_round"),
                competitor_comparison_triggered=bool(comparison.get("candidate")),
                discrimination_executed=bool(discrimination),
                material_packet_changed=discrimination.get("material_packet_changed"),
                strict_followups=len(event.get("strict_followups",[]))))
        g=growth[case,arm]
        result.append({"case":case,"arm":arm,"JRA":row["metrics"]["JRA"],"status":row["status"],
            "rank1":row["final_predictions"][0] if row["final_predictions"] else None,
            "cost":{k:row[k] for k in ("models","tools","tokens","input_tokens","output_tokens","automatic_reads","exact_repeated_receipts","native_invalid")},
            "request_groups":row["request_groups"],"trigger_counts":dict(trigger_counts),
            "acquisitions":acquisitions,"automatic_context":context,
            "request_growth":{k:g[k] for k in ("diagnostic_rounds","first_diagnostic_input_tokens",
                "last_diagnostic_input_tokens","max_diagnostic_input_tokens","held_events","held_feedback_requests","cdea_feedback_requests")},
            "format_finishes":dict(Counter(safe(r.get("finish_reason")) or "other" for r in journal)),
            "review_events":review_events})
        print(json.dumps({"round14_mechanism":result[-1]},sort_keys=True),flush=True)
    totals={}
    for arm in sorted({r["arm"] for r in result}):
        selected=[r for r in result if r["arm"]==arm]
        triggers=Counter()
        for r in selected:
            triggers.update(r["trigger_counts"])
        totals[arm]={"runs":len(selected),"trigger_counts":dict(triggers),
            "review_events":sum(len(r["review_events"]) for r in selected),
            "competitive_comparisons":sum(e["competitor_comparison_triggered"] for r in selected for e in r["review_events"]),
            "directed_discrimination":sum(e["discrimination_executed"] for r in selected for e in r["review_events"]),
            "material_discrimination_changes":sum(e["material_packet_changed"] is True for r in selected for e in r["review_events"])}
    report={"scope":"actual_event_and_cost_audit_not_causal_attribution","new_model_requests":0,
            "new_tool_calls":0,"completed_runs":len(result),"arms":totals,"rows":result}
    (out/"mechanism.json").write_text(json.dumps(report,indent=2,sort_keys=True))
    print(json.dumps({"round14_mechanism_summary":{k:v for k,v in report.items() if k!="rows"}},sort_keys=True),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("frozen","runs","aggregate","out"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    try:
        main(a.frozen.resolve(),a.runs.resolve(),a.aggregate.resolve(),a.out.resolve())
    except Exception as exc:
        traceback.print_tb(exc.__traceback__)
        sys.exit("Round 14 audit failed: "+type(exc).__name__)
