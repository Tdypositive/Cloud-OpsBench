"""Current-gate replay of historical seventh-round drafts and hard coverage.

Keep the previous direct-fill experiment separate from native factorial runs.
Use exact archived observations, never current case contents or new tool
execution to evaluate a draft. Join frozen official scores only after all
gate decisions. Structural rejection is not a semantic error attribution.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def structure(trace):
    kinds=Counter()
    seen=set()
    run=longest=0
    first_repeat=None
    attempts=Counter()
    for i,s in enumerate(trace.get("steps",[]),1):
        k=s.get("action_type")
        k=k if k in {"tool","internal","submit","invalid","review"} else "other"
        kinds[k]+=1
        a=s.get("action_name")
        args=s.get("action_input")
        error=s.get("error")
        raw=s.get("observation")
        novel=False
        if k=="tool":
            key=json.dumps([a,args],sort_keys=True,ensure_ascii=False)
            if error:
                attempts[key]+=1
                if attempts[key]>1 and first_repeat is None:
                    first_repeat=i
            elif isinstance(raw,str) and raw.strip():
                receipt=(key,sha256(raw.encode()).hexdigest())
                novel=receipt not in seen
                seen.add(receipt)
        run=0 if novel else run+1
        longest=max(longest,run)
    return {"native_step_types":dict(kinds),"longest_steps_without_new_nonempty_native_tool_return":longest,
            "first_repeated_failed_native_request_index":first_repeat,
            "repeated_failed_native_attempts":sum(max(0,n-1) for n in attempts.values())}


def audit(frozen,runs,aggregate):
    sys.path.insert(0,str(frozen/"agents/cloudops_skill_agent"))
    from adapters import engine
    from native_baseline import native_module
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot_candidates,evaluate_snapshot
    from asrs_competition_plan import competition_gaps
    from asrs_bounded import graded_decide,qualified_alternative
    from native_stop_recovery import continuation
    from asrs_draft_score import terminal_draft
    from runtime.core import StepRecord
    plan=read(runs/"plan.json")
    out=[]
    with engine(frozen) as runtime:
        rules=runtime.component.load_rules()
        native=native_module(frozen)
        for item in plan["assignments"]:
            case=item["case"]
            system,category,_=case.split("/")
            registry=native.build_tool_registry(native.create_k8s_tools(str(frozen/"benchmark"/case),
                system=native.TOOL_SYSTEM[system],fault_category=category))
            for arm in item["arms"]:
                p=runs/case/arm
                result=read(p/"result.json")
                trace=read(p/"trace.json")
                events=read(p/"reviews.json")
                ledger=EvidenceLedger(trace["metadata"]["namespace"])
                historic=read(p/"ledger.json")
                rows=read(p/"observations.json")
                for r,e in zip(rows,historic,strict=True):
                    assert r["step"]==e["step"] and r["tool"]==e["tool"] and r["arguments"]==e["args"]
                    assert sha256(r["observation"].encode()).hexdigest()==e["observation_sha256"]
                    ledger.append(StepRecord(step_id=r["step"],prompt="",raw_model_output="",
                        action_type="tool",action_name=r["tool"],action_input=r["arguments"],
                        observation=r["observation"],error=r["error"]))
                row={"case":case,"arm":arm,"historical_status":result["status"],
                     "model_requests":result["model_calls"],"receipts":len(rows),**structure(trace)}
                if result["status"]=="accept":
                    proposals=result["predictions"]
                else:
                    pred,_=terminal_draft(result,events)
                    proposals=events[-1]["draft"]["top_3_predictions"] if pred else []
                if proposals:
                    lead=proposals[0]["root_cause"]+"@"+proposals[0]["fault_object"]
                    evaluated=evaluate_snapshot_candidates(ledger,proposals,runtime.component,rules,observable=True)
                    c,info=next((c,i) for c,i in evaluated if c.identity==lead)
                    rt=max(0,plan["settings"]["tools"]-result["tools"])
                    rm=max(0,plan["settings"]["models"]-result["model_calls"])
                    comp=competition_gaps(evaluated,lead,ledger,registry,set(),rt,include_material=True)
                    gate=graded_decide(evaluated,proposed=lead,format_valid=True,
                        remaining_tools=rt,remaining_models=rm,competition=comp,observable=True)
                    follow=continuation(evaluated,lead,ledger,registry,gate,
                        remaining_tools=rt,remaining_models=rm,previous_version=None)
                    alternative=qualified_alternative(evaluated,lead,observable=True) if gate["decision"]!="accept" else None
                    row.update(current_conditions=dict(c.conditions),current_gate=gate["decision"],
                               current_validator=info.get("validator"),current_continuation_eligible=follow is not None,
                               current_alternative_eligible=alternative is not None)
                out.append(row)
        # Public fault vocabulary probe, not a fabricated observed diagnosis.
        # The current node fallback cannot handle any app/ code candidate.
        for cause in sorted(k for k in rules if k.startswith("code_")):
            candidate,info=evaluate_snapshot(EvidenceLedger("example"),{"root_cause":cause,
                "fault_object":"app/example"},runtime.component,rules,observable=True)
            print(json.dumps({"hard_validator_route":{"cause":cause,"validator":info.get("validator"),
                "conditions":dict(candidate.conditions),"declared_source_checks":len(info.get("semantic_source_checks",[])),
                "declared_next_checks":len(info.get("next_checks",[])),
                "scope":"empty_ledger_route_probe_not_real_case_or_causal_evidence"}}))
    official=read(aggregate/"score.json")
    scores={(r["case"],r["arm"]):r["metrics"] for r in official["per_case_official_metrics"]}
    drafts={(r["case"],r["arm"]):r["draft_metrics"]["JRA"]
            for r in official.get("supplementary_terminal_draft_scores",{}).get("rows",[])}
    counts=Counter()
    for row in out:
        k=(row["case"],row["arm"])
        m=scores[k]
        row["official_metrics"]={k:m[k] for k in ("CA","FA","JRA","ECR")}
        correct=m["JRA"] if row["historical_status"]=="accept" else drafts.get(k)
        counts["runs"]+=1
        if correct is not None and "current_gate" in row:
            prefix="correct" if correct else "wrong"
            counts[prefix+"_drafts"]+=1
            counts[prefix+"_gate_eligible"]+=row["current_gate"]=="accept"
            counts[prefix+"_continuation_eligible"]+=row["current_continuation_eligible"]
        print(json.dumps({"seventh_current_gate_row":row}))
    print(json.dumps({"seventh_current_gate_summary":dict(counts),
        "new_model_requests":0,"new_tool_calls":0,"scope":"separate_retrospective_direct_fill_cohort_not_live_accuracy"}))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    for arg in ("frozen","runs","aggregate"):
        p.add_argument("--"+arg,type=Path,required=True)
    a=p.parse_args()
    audit(a.frozen.resolve(),a.runs.resolve(),a.aggregate.resolve())
