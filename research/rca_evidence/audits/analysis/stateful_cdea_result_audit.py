"""Offline analysis of actual archived results. No provider, raw prompts or source dumps."""
from collections import Counter
from pathlib import Path
from hashlib import sha256
import json
import sys


def read(path):
    return json.loads(path.read_text())


def main(root, round_id):
    runs=root/"runs"
    plan=read(runs/"plan.json")
    score=read(root/"original/score.json")
    report=read(root/"original/report.json")
    assert report["plan_id"]==plan["plan_id"]
    assert score["diagnostics"]==report
    assert report["completed"]==report["planned_runs"]==sum(len(a["arms"]) for a in plan["assignments"])
    metrics={(r["case"],r["arm"]):r["metrics"] for r in score["per_case_metrics"]}
    rows={(r["case"],r["arm"]):r for r in report["runs"]}
    print(json.dumps(dict(round=round_id,official_metrics=score["metrics_on_common_cases"],costs=report["arms"],scope="historical_development_not_confirmatory")))
    totals=Counter()
    for a in plan["assignments"]:
        case=a["case"]
        for arm in a["arms"]:
            if arm not in ("native_baseline","native_cdea"):
                continue
            path=runs/case/arm
            result=read(path/"result.json")
            trace=read(path/"trace.json")
            row=rows[case,arm]
            assert result["model_calls"]==row["model_calls"] and result["tools"]==row["tools"]
            data=dict(round=round_id,case=case,arm=arm,status=result["status"],
                      metrics=metrics.get((case,arm)),predictions=result["predictions"],
                      tools=row["tools"],models=row["model_calls"],automatic_reads=row["automatic_reads"],
                      tokens=row["model_accounting"].get("total_tokens"),
                      actions=[dict(step=s.get("step_id"),kind=s.get("action_type"),tool=s.get("action_name"),
                                    error=bool(s.get("error"))) for s in trace["steps"]])
            if arm=="native_cdea":
                ledger=read(path/"ledger.json")
                observations=read(path/"observations.json")
                assert len(ledger)==len(observations)
                for e,o in zip(ledger,observations,strict=True):
                    assert e["step"]==o["step"] and sha256(o["observation"].encode()).hexdigest()==e["observation_sha256"]
                advice=read(path/"advice.json")
                data["reads"]=[dict(ref=e["step"],tool=e["tool"],status=e["status"]) for e in ledger]
                data["acquisition"]=[dict(ref=(r.get("read") or {}).get("receipt",{}).get("step"),
                    source_step=r.get("source_step"),status=r.get("status"),trigger=r.get("trigger"),
                    intended=(r.get("selected_basis") or {}).get("declared_tests",[]),
                    targets=(r.get("selected_basis") or {}).get("candidate_obligations",[]),
                    actual=(r.get("actual_diagnostic_effect") or {}).get("declared_candidate_matches",[]),
                    priority_changed=bool((r.get("decision") or {}).get("candidate_value_priority")))
                    for r in advice]
                if plan.get("stateful_cdea"):
                    online=result["online_evidence"]
                    frames=online["semantic_shadow"]["frames"]
                    interventions=online["interventions"]
                    assert len(frames)==len(interventions)==len(trace["steps"])==len(online["semantic_use"])
                    assert all(i["tool_calls_before"]==i["tool_calls_after"] for i in interventions if i["mode"]=="yield")
                    state=online["state"]
                    assert state["E"]==[e["step"] for e in ledger]
                    effects=Counter(a["effect"]["outcome"] for a in state["A"])
                    rejected=Counter(x for f in frames for x in f["rejected"])
                    sem=state.get("semantic",{})
                    mapped=sem.get("H_proposed",{})
                    counts=Counter(i["tier"] for i in interventions)
                    data.update(semantic=dict(frames=len(frames),parsed=sum(f["parsed"] for f in frames),
                        proposal_blocks=sum(f["proposal_block_present"] for f in frames),
                        admitted=sum(len(f["proposals"]) for f in frames),rejected=rejected,
                        active=sem.get("active_proposals",0),quarantined=len(sem.get("quarantined",[])),
                        mapped=sum(h.get("canonical_status")=="mapped" for h in mapped.values()),
                        edges=[dict(candidate=h.get("canonical_identity"),condition=e["condition"],direction=e["direction"],
                            refs=[c["ref"] for c in e["citations"]],agreement=e.get("independent_candidate_check"))
                            for h in mapped.values() for e in h["edges"] if h.get("canonical_status")=="mapped"]),
                        intervention_counts=counts,interventions=[dict(step=i["request_step"],tier=i["tier"],mode=i["mode"],reason=i["reason"],extra_tools=i["tool_calls_after"]-i["tool_calls_before"]) for i in interventions],
                        receipt_effects=effects,semantic_use=online["semantic_use"],final_verdicts=state["V"],
                        exact_goal_matches=sum(len((r.get("actual_diagnostic_effect") or {}).get("declared_candidate_matches",[])) for r in advice),
                        priority_changes=sum(bool((r.get("decision") or {}).get("candidate_value_priority")) for r in advice))
                    totals.update(dict(frames=len(frames),blocks=data["semantic"]["proposal_blocks"],admitted=data["semantic"]["admitted"],
                        rejected=sum(rejected.values()),active=data["semantic"]["active"],mapped=data["semantic"]["mapped"],
                        yields=sum(i["mode"]=="yield" for i in interventions),semantic_yields=counts["semantic"],
                        observation_yields=counts["observation"],verified_yields=counts["verified"],exact_goal_matches=data["exact_goal_matches"],
                        priority_changes=data["priority_changes"]))
            print(json.dumps(data,ensure_ascii=True,sort_keys=True))
    print(json.dumps(dict(round=round_id,completed_audit=True,totals=totals,provider_requests=0,
                          raw_prompts_printed=False,raw_observations_printed=False)))


if __name__=="__main__":
    main(Path(sys.argv[1]),int(sys.argv[2]))
