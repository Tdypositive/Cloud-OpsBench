"""Reproduce the tenth pilot from byte-verified private archives; export only numeric/controlled structural witnesses."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import mean
import sys

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def main(frozen,runs,aggregate,out):
    sys.path.insert(0,str(frozen/"research/rca_evidence/runtime"))
    sys.path.insert(0,str(frozen/"agents/cloudops_skill_agent"))
    from native_main_experiment import score, ARMS, arm_path
    from hard_pilot_analysis import analyze,freeze
    from native_independent_evidence import observations
    from native_failure_mining import receipt_witnesses
    import history_step_audit
    # The frozen detector in later rounds emits the additional controlled
    # reuse warning. Extend only this audit's event vocabulary, not frozen
    # scoring, evidence, detector behavior or original archived outputs.
    from native_progress import guidance
    extra="repeated_receipt_reuse_without_new_evidence"
    try:
        guidance(extra)
    except KeyError:
        pass
    else:
        history_step_audit.WARNINGS.add(extra)
    native_prefix=history_step_audit.native_prefix
    from asrs_draft_score import terminal_draft
    from evaluation import prediction_scores,load_ground_truth
    plan=read(runs/"plan.json")
    assert plan==read(aggregate/"plan.json")
    assert freeze(plan,aggregate/"cohort.json")==read(aggregate/"analysis-contract.json")
    official=score(frozen,runs)
    assert official==read(aggregate/"score.json") and official["diagnostics"]==read(aggregate/"report.json")
    analysis=analyze(frozen,runs,official)
    assert analysis==read(aggregate/"analysis.json")
    keys={(i["case"],a) for i in plan["assignments"] for a in i["arms"]}
    m={(r["case"],r["arm"]):r["metrics"] for r in official["per_case_metrics"]}
    full={(r["case"],r["arm"]):r for r in analysis["full_receipt_rows"]}
    cost={(r["case"],r["arm"]):r for r in official["diagnostics"]["runs"]}
    assert set(m)==set(full)==set(cost)==keys and len(keys)==12
    rows=[]
    for case,arm in sorted(keys):
        path=arm_path(runs,case,arm)
        result=read(path/"result.json")
        trace=read(path/"trace.json")
        events=read(path/"reviews.json") if arm!="native_baseline" else []
        advice=read(path/"advice.json") if arm!="native_baseline" else []
        receipts=observations(path,arm,trace)
        journal=[json.loads(s) for s in (path/"model.jsonl").read_text().splitlines() if s.strip()]
        assert len(journal)==result["model_calls"]
        assert all(isinstance(r["prompt"],str) and sha256(r["prompt"].encode()).hexdigest()==r["prompt_sha256"]
                   and isinstance(r["text"],str) for r in journal)
        sem_rounds={r["round"] for r in journal if r.get("request_kind")=="performance_semantic_shadow"}
        numbered={a["model_call"] for e in events for a in e.get("review_attempts",[]) if type(a.get("model_call")) is int}
        assert not sem_rounds&numbered
        usage=cost[case,arm]["model_accounting"]
        group={g:{"calls":0,"input_tokens":0,"output_tokens":0,"missing_usage":0} for g in ("diagnostic","semantic","numbered")}
        for r in journal:
            g=group["semantic" if r["round"] in sem_rounds else "numbered" if r["round"] in numbered else "diagnostic"]
            g["calls"]+=1
            u=r.get("usage") or {}
            if all(type(u.get(k)) is int and u[k]>=0 for k in ("prompt_tokens","completion_tokens")):
                g["input_tokens"]+=u["prompt_tokens"]
                g["output_tokens"]+=u["completion_tokens"]
            else:
                g["missing_usage"]+=1
        terminal={}
        _,category,name=case.split("/")
        if events:
            e=events[-1]
            gate=e.get("asrs_decision") or {}
            sem=e.get("performance_semantic_shadow") or {}
            stop=e.get("semantic_stop_shadow") or {}
            draft,reason=terminal_draft(result,events)
            conditions=gate.get("conditions",{}).get(gate.get("proposed"),{})
            terminal={"decision":e.get("decision"),"reason":gate.get("reason"),
                      "review_phase":e.get("review_phase"),"qualification":gate.get("qualification"),
                      "conditions":{k:conditions.get(k) for k in "BMLX"},
                      "draft_correct":prediction_scores([draft],load_ground_truth(frozen/"process-label/boutique"/category,name))["JRA"]==1 if draft else None,
                      "draft_unscoreable_reason":reason,
                      "semantic_status":sem.get("status"),"semantic_verdict":sem.get("comparative_verdict"),
                      "semantic_reasons":stop.get("reasons",[]),
                      "material_rivals":len(gate.get("material_rivals") or []),
                      "reachability":(e.get("native_gap_reachability") or {}).get("state")}
        # Terminal values above are controlled runtime identifiers, not rationale.
        def safe(v):
            import re
            if isinstance(v,str):
                return v if re.fullmatch(r"[A-Za-z0-9_]{1,100}",v) else "noncode_omitted"
            if isinstance(v,list):
                return [safe(x) for x in v]
            if isinstance(v,dict):
                return {k:safe(x) for k,x in v.items()}
            return v
        terminal=safe(terminal)
        prefix=native_prefix(trace)
        repeats=receipt_witnesses(receipts)
        row={"case":case,"arm":arm,"status":result["status"],"metrics":m[case,arm],
             "full_process":full[case,arm]["supplementary_full_receipt_process"],
             "outcome_witness":full[case,arm]["outcome_witness"],
             "tools":result["tools"],"models":result["model_calls"],
             "input_tokens":usage["input_tokens"],"output_tokens":usage["output_tokens"],"tokens":usage["total_tokens"],
             "elapsed_seconds":cost[case,arm]["elapsed_seconds"],"request_groups":group,
             "automatic_reads":sum(r["step"]<0 for r in read(path/"observations.json")) if arm!="native_baseline" else 0,
             "exact_repeated_receipts":len(repeats),
             "native_invalid":prefix["counts"].get("steps_invalid",0),
             "native_steps":prefix["counts"].get("native_steps",0),
             "longest_no_novel_native_receipt":prefix["longest_no_novel_native_receipt_streak"],
             "progress_prompts":sum("## CDEA investigation progress" in r["prompt"] for r in journal),
             "stall_attempts":sum(a.get("trigger")=="investigation_stall" for a in advice),
             "stall_reads":sum(a.get("trigger")=="investigation_stall" and a.get("status")=="read" for a in advice),
             "continuations":sum("native_continuation" in e for e in events),
             "redrafts":sum("semantic_redraft" in e or "cross_family_redraft" in e for e in events),
             "review_events":len(events),"terminal":terminal}
        # Export structural per-step witnesses only, never raw prompts, arguments,
        # source text, observations or model reasoning. Post-hoc score isolated.
        def safe_id(v):
            import re
            return v if isinstance(v,str) and re.fullmatch(r"[A-Za-z0-9_./@-]{1,120}",v) else None
        diag=[r for r in journal if r["round"] not in sem_rounds|numbered]
        assert len(diag)==len(trace["steps"])
        row["steps"]=[{"step":s["step_id"],"kind":safe_id(s.get("action_type")),
                       "action":safe_id(s.get("action_name")),"error":bool(s.get("error")),
                       "finish":safe_id(r.get("finish_reason")),"output_tokens":(r.get("usage") or {}).get("completion_tokens")}
                      for s,r in zip(trace["steps"],diag,strict=True)]
        row["automatic_observations"]=[{"step":r["step"],"tool":safe_id(r.get("tool")),"status":safe_id(r.get("status"))}
                                       for r in read(path/"observations.json") if r["step"]<0] if arm!="native_baseline" else []
        row["advice_statuses"]=dict(Counter(safe_id(a.get("status")) or "other" for a in advice))
        row["submissions"]=[]
        truth=load_ground_truth(frozen/"process-label/boutique"/category,name)
        for e in events:
            lead=e.get("lead_candidate") or {}
            gate=e.get("asrs_decision") or {}
            sem=e.get("performance_semantic_shadow") or {}
            c=gate.get("conditions",{}).get(gate.get("proposed"),{})
            if all(isinstance(lead.get(k),str) for k in ("fault_object","root_cause")):
                pred={k:lead[k] for k in ("fault_object","root_cause")}
                draft_correct=prediction_scores([pred],truth)["JRA"]==1
            else:
                draft_correct=None
            row["submissions"].append({"step":e.get("round"),"decision":safe_id(e.get("decision")),
                  "candidate_cause":safe_id(lead.get("root_cause")),"candidate_object":safe_id(lead.get("fault_object")),
                  "draft_correct":draft_correct,"conditions":{k:safe_id(c.get(k)) for k in "BMLX"},
                  "semantic_status":safe_id(sem.get("status")),"semantic_verdict":safe_id(sem.get("comparative_verdict")),
                  "reachability":safe((e.get("native_gap_reachability") or {})),
                  "semantic_reasons":safe((e.get("semantic_stop_shadow") or {}).get("reasons",[])),
                  "continuation":"native_continuation" in e})
        row["final_predictions"]=[{"root_cause":safe_id(p.get("root_cause")),"fault_object":safe_id(p.get("fault_object"))}
                                  for p in result.get("predictions",[]) if isinstance(p,dict)]
        rows.append(row)
        print(json.dumps({"tenth_case":row},sort_keys=True))
    arms={}
    for arm in ARMS:
        r=[x for x in rows if x["arm"]==arm]
        arms[arm]={"count":len(r),"statuses":dict(Counter(x["status"] for x in r)),
                   "official":{k:mean(x["metrics"][k] for x in r) for k in ("JRA","CA","FA","MC","EOC","ECR","EE","steps","RAR","invalid_actions")},
                   "full_process":{k:mean(x["full_process"][k] for x in r) for k in ("MC","EOC","ECR","EE")},
                   "outcome_witnesses":dict(Counter(x["outcome_witness"] for x in r)),
                   "correct_held_drafts":sum(x["status"]!="accept" and x["terminal"].get("draft_correct") is True for x in r),
                   "incorrect_held_drafts":sum(x["status"]!="accept" and x["terminal"].get("draft_correct") is False for x in r),
                   "held_unscoreable_drafts":sum(x["status"]!="accept" and x["terminal"].get("draft_correct") is None for x in r),
                   "mean_cost":{k:mean(x[k] for x in r if x[k] is not None) if any(x[k] is not None for x in r) else None for k in ("tools","models","input_tokens","output_tokens","tokens","elapsed_seconds")},
                   "totals":{k:sum(x[k] for x in r) for k in ("automatic_reads","exact_repeated_receipts","native_invalid","progress_prompts","stall_attempts","stall_reads","continuations","redrafts","review_events","models")},
                   "complete_token_usage_runs":sum(x["tokens"] is not None for x in r),
                   "request_groups":{g:{k:sum(x["request_groups"][g][k] for x in r) for k in ("calls","input_tokens","output_tokens","missing_usage")} for g in ("diagnostic","semantic","numbered")},
                   "category_jra":{cat:mean(x["metrics"]["JRA"] for x in r if x["case"].split("/")[1]==cat) for cat in ("codedefect","performance")},
                   "terminal_reasons":dict(Counter(x["terminal"].get("reason") or "none" for x in r if x["status"]!="accept"))}
    summary={"score_exactly_reproduced":True,"analysis_exactly_reproduced":True,
             "complete_runs":12,"full_prompt_rows":sum(x["models"] for x in rows),"arms":arms,
             "paired_accuracy":analysis["paired_accuracy"],"paired_interaction":analysis["paired_interaction"],
             "outcome_transitions":official["planned_outcomes"]["outcome_transitions_all_planned"],
             "independent_evidence_ratings_collected":0,"new_model_requests":0,"new_tool_calls":0}
    print(json.dumps({"tenth_summary":summary},sort_keys=True))
    out.write_text(json.dumps({"summary":summary,"rows":rows},indent=2,sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("frozen","runs","aggregate","out"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.runs.resolve(),a.aggregate.resolve(),a.out.resolve())
