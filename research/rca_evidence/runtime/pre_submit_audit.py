"""Post-run pre-submit progress audit. Never export raw prompts, arguments,
observations, candidate names, hashes or model outputs. No decision effect.
Trace steps and request journal are separate axes; review calls need not
correspond one-to-one with trace steps.
"""
from collections import Counter
import json
from acquisition_trace import wire_identity
from observation_helpers import response_status

FINISH = {"stop","length","content_filter","tool_calls","function_call"}
REQUEST = {"received","api_rejected","unknown_dispatch","run_failure"}


def summarize(trace, journal):
    steps=trace.get("steps",[]) if isinstance(trace,dict) else []
    counts=Counter()
    seen=set()
    requested=set()
    observed=set()
    streak=longest=0
    submit=False
    for step in steps:
        if step.get("action_name")=="Submit":
            submit=True
            break
        action=step.get("action_type")
        counts["steps"]+=1
        progress=False
        # Rejected named requests may remain in native traces as invalid
        # steps. Count recorded request identities separately from actual
        # tool-typed steps; missing parsed identity is not inferred.
        name=step.get("action_name")
        args=step.get("action_input")
        if isinstance(name,str) and name and isinstance(args,dict):
            requested_wire=json.dumps(wire_identity(name,args),sort_keys=True)
            counts["recorded_named_requests"]+=1
            if requested_wire in requested:
                counts["repeated_requested_identity"]+=1
            requested.add(requested_wire)
            if action!="tool":
                counts["non_tool_named_requests"]+=1
        if action=="tool" and isinstance(step.get("action_input"),dict):
            counts["tool_steps"]+=1
            wire=json.dumps(wire_identity(step.get("action_name"),step["action_input"]),sort_keys=True)
            if wire in seen:
                counts["repeated_tool_identity"]+=1
            seen.add(wire)
            raw=step.get("observation")
            status="error" if step.get("error") else response_status(raw)
            counts["tool_"+status]+=1
            if status=="observed":
                identity=(wire,json.dumps(raw,sort_keys=True))
                if identity not in observed:
                    observed.add(identity)
                    counts["new_observed_receipts"]+=1
                    progress=True
                else:
                    counts["repeated_observed_receipts"]+=1
        else:
            counts["invalid_or_non_tool_steps"]+=1
        streak=0 if progress else streak+1
        longest=max(longest,streak)
    recovery_counts=Counter()
    recovery_planner_counts=Counter()
    for row in journal:
        event=row.get("progress_recovery")
        if isinstance(event,dict) and event.get("mode") in {"shadow","guidance","planned_guidance"} and event.get("reason") in {"repeated_unparsed_output","repeated_request_without_new_receipt","repeated_internal_action_without_new_receipt"}:
            recovery_counts[event["mode"]+":"+event["reason"]]+=1
            if event.get("planner_status") in {"selected","no_tool_budget","no_validator_pool","no_unattempted_admitted_read","no_reachable_read","no_current_advisor_offer"}:
                recovery_planner_counts[event["planner_status"]]+=1
    finishes=Counter()
    requests=Counter()
    prompts=set()
    repeated=0
    for row in journal:
        status=row.get("status")
        requests[status if isinstance(status,str) and status in REQUEST else "other"]+=1
        finish=row.get("finish_reason")
        finishes[finish if isinstance(finish,str) and finish in FINISH else "missing" if finish is None else "other"]+=1
        prompt=row.get("prompt_sha256")
        if isinstance(prompt,str) and prompt:
            repeated+=prompt in prompts
            prompts.add(prompt)
    return {"scope":"before_first_submit_attempt_trace_and_whole_run_model_journal_not_causal_attribution",
            "first_submit_attempt_seen":submit,"pre_submit_counts":dict(counts),
            "longest_without_new_observed_receipt":longest,
            "whole_run_request_statuses":dict(requests),"whole_run_finish_reasons":dict(finishes),
            "whole_run_repeated_prompt_count":repeated if journal else None,
            "trace_present":trace is not None,"journal_present":bool(journal),
            **({"progress_recovery_counts":dict(recovery_counts)} if recovery_counts else {}),
            **({"progress_recovery_planner_counts":dict(recovery_planner_counts)} if recovery_planner_counts else {})}


def from_run(path):
    trace_path=path/"trace.json"
    journal_path=path/"model.jsonl"
    trace=json.loads(trace_path.read_text(encoding="utf-8")) if trace_path.is_file() else None
    journal=[json.loads(line) for line in journal_path.read_text(encoding="utf-8").splitlines() if line.strip()] if journal_path.is_file() else []
    result=summarize(trace,journal)
    result["journal_present"]=journal_path.is_file()
    return result
