"""Validate the separate semantic experiment arm before official scoring.

A semantic-qualified accepted trace must retain its original stalled gate,
validated comparative review, matching numbered review and charged request.
Never reconstruct causal conditions from model judgments or access labels.
"""
import json
import re


QUALIFICATION="observable_semantic_comparison_not_global_exclusion"


def verify_semantic_result(path, mode, result, events):
    if mode not in {"shadow","assisted"}:
        raise ValueError("Unknown semantic experimental mode")
    execution=json.loads((path/"execution.json").read_text(encoding="utf-8"))
    if execution.get("semantic_mode")!=mode:
        raise ValueError("Missing or mismatched semantic mode marker")
    for event in events:
        active=event.get("experimental_stop_policy")
        if event.get("asrs_policy")=="observable_sufficient":
            if (active=="observable_semantic_assisted_v1") != (mode=="assisted"):
                raise ValueError("Semantic policy marker does not match assigned mode")
        if mode!="assisted" and "native_gate_before_semantic" in event:
            raise ValueError("Shadow arm activated semantic stopping")
    if result.get("status")!="accept":
        return
    if not events:
        raise ValueError("Accepted semantic experiment lacks stopping event")
    event=events[-1]
    gate=event.get("asrs_decision",{})
    from code_semantic_review import QUALIFICATION as CODE_QUALIFICATION
    if gate.get("qualification")==CODE_QUALIFICATION:
        return verify_code_result(path,mode,event)
    if gate.get("qualification")!=QUALIFICATION:
        if "native_gate_before_semantic" in event:
            raise ValueError("Unrecognized semantic acceptance qualification")
        return
    before=event.get("native_gate_before_semantic",{})
    stop=event.get("semantic_stop_shadow",{})
    review=event.get("performance_semantic_shadow",{})
    proposed=gate.get("proposed")
    conditions=gate.get("conditions",{}).get(proposed,{})
    refs=review.get("code_indication_refs")
    packet=review.get("packet_id")
    if (mode!="assisted" or not isinstance(proposed,str) or not proposed.startswith("pod_cpu_overload@app/")
            or gate.get("decision")!="accept" or gate.get("terminal_status")!="resolved_observable_semantic"
            or gate.get("eligible")!=[proposed]
            or event.get("decision")!="accept" or event.get("verification")!=QUALIFICATION
            or before.get("decision")!="abstain" or before.get("terminal_status")!="stalled"
            or before.get("proposed")!=proposed or before.get("conditions")!=gate.get("conditions")
            or conditions.get("B")!="supported" or any(conditions.get(k) not in {"unknown","supported"} for k in "MLX")
            or stop.get("candidate")!=proposed or stop.get("decision")!="eligible_for_experimental_review"
            or stop.get("qualification")!=QUALIFICATION or stop.get("reasons")!=[]
            or stop.get("native_acceptance_authorized") is not False
            or stop.get("required_next_action")!="numbered_review"
            or stop.get("causal_conditions")!=conditions
            or (stop.get("packet_qualification") or {}).get("qualified") is not True
            or review.get("status")!="structurally_valid_semantic_assessment"
            or review.get("comparative_verdict")!="resource_pressure_more_supported"
            or review.get("native_acceptance_authorized") is not False
            or review.get("unknown_source_count")!=0 or refs!=[]
            or not isinstance(packet,str) or not re.fullmatch(r"[0-9a-f]{64}",packet)
            or event.get("verdict")!="supported" or not event.get("evidence")
            or event.get("lead_candidate")!=event.get("reviewed_candidate")
            or not event.get("review_attempts")
            or [t.get("action") for t in event.get("stop_transitions",[])][-2:]!=["review","accept"]):
        raise ValueError("Semantic acceptance lacks its required qualified review")
    journal=[json.loads(line) for line in (path/"model.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    round_id=review.get("request_round")
    if type(round_id) is not int:
        raise ValueError("Missing semantic request identity")
    matches=[r for r in journal if r.get("round")==round_id]
    if (len(matches)!=1 or matches[0].get("request_kind")!="performance_semantic_shadow"
            or matches[0].get("status")!="received" or matches[0].get("finish_reason")!="stop"):
        raise ValueError("Missing charged semantic response")


def verify_code_result(path,mode,event):
    """Reconstruct exact packet and response before admitting code-qualified results."""
    from hashlib import sha256
    from types import SimpleNamespace
    from asrs_code_defect import code_conditions
    from code_semantic_review import (QUALIFICATION,CAUSES,prepare_packet,validate_response,
                                      packet_qualification,review_prompt)
    from evidence_ledger import EvidenceLedger
    gate=event.get("asrs_decision",{})
    before=event.get("native_gate_before_semantic",{})
    stop=event.get("semantic_stop_shadow",{})
    review=event.get("performance_semantic_shadow",{})
    proposed=gate.get("proposed")
    cause,sep,target=(proposed or "").partition("@")
    conditions=gate.get("conditions",{}).get(proposed,{})
    if (mode!="assisted" or cause not in CAUSES or not sep or not target.startswith("app/")
            or gate.get("decision")!="accept" or gate.get("terminal_status")!="resolved_observable_semantic"
            or gate.get("eligible")!=[proposed] or event.get("decision")!="accept"
            or event.get("verification")!=QUALIFICATION
            or before.get("decision")!="abstain" or before.get("terminal_status")!="stalled"
            or before.get("proposed")!=proposed or before.get("conditions")!=gate.get("conditions")
            or conditions.get("B")!="supported" or any(conditions.get(k) not in {"unknown","supported"} for k in "MLX")
            or stop.get("candidate")!=proposed or stop.get("decision")!="eligible_for_experimental_review"
            or stop.get("qualification")!=QUALIFICATION or stop.get("reasons")!=[]
            or stop.get("native_acceptance_authorized") is not False
            or stop.get("required_next_action")!="numbered_review" or stop.get("causal_conditions")!=conditions
            or (stop.get("packet_qualification") or {}).get("qualified") is not True
            or event.get("verdict")!="supported" or not event.get("evidence")
            or event.get("lead_candidate")!=event.get("reviewed_candidate") or not event.get("review_attempts")
            or [t.get("action") for t in event.get("stop_transitions",[])][-2:]!=["review","accept"]):
        raise ValueError("Code semantic acceptance lacks a matched stopping event")
    if (before.get("material_rivals") or before.get("conflicting_candidates") or before.get("next_action") is not None
            or before.get("blocked_by")=="budget"):
        raise ValueError("Code semantic acceptance bypassed native obligations")
    competition=before.get("observable_competition")
    if (not isinstance(competition,dict) or "positive_or_unassessed_read_rivals" not in competition
            or "pending_discriminative_reads" not in competition or competition["positive_or_unassessed_read_rivals"]
            or competition["pending_discriminative_reads"]):
        raise ValueError("Code semantic acceptance bypassed material competition")
    trace=json.loads((path/"trace.json").read_text(encoding="utf-8"))
    ledger=EvidenceLedger(trace["metadata"]["namespace"])
    raw_rows=json.loads((path/"observations.json").read_text(encoding="utf-8"))
    for row in raw_rows:
        if sha256(row["observation"].encode()).hexdigest()!=row["observation_sha256"]:
            raise ValueError("Code semantic observation changed")
        ledger.append(SimpleNamespace(step_id=row["step"],action_name=row["tool"],
            action_input=row["arguments"],observation=row["observation"],error=row["error"]))
    candidate,info=code_conditions(ledger,{"root_cause":cause,"fault_object":target},observable=True)
    packet=prepare_packet(ledger,candidate,info)["packet"]
    if packet is None or dict(candidate.conditions)!=conditions or packet["packet_id"]!=review.get("packet_id"):
        raise ValueError("Code semantic acceptance not bound to actual observation packet")
    journal=[json.loads(line) for line in (path/"model.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    matches=[r for r in journal if r.get("round")==review.get("request_round")]
    if (len(matches)!=1 or matches[0].get("request_kind")!="performance_semantic_shadow"
            or matches[0].get("packet_id")!=packet["packet_id"] or matches[0].get("status")!="received"
            or matches[0].get("finish_reason")!="stop"):
        raise ValueError("Missing charged code semantic review")
    row=matches[0]
    if sha256(review_prompt(packet).encode()).hexdigest()!=row.get("prompt_sha256"):
        raise ValueError("Code semantic request is not the frozen evidence packet")
    checked=validate_response(packet,json.loads(row["text"]))
    if (checked is None or any(review.get(k)!=v for k,v in checked.items())
            or packet_qualification(packet,checked,candidate).get("qualified") is not True):
        raise ValueError("Code semantic response is not a valid matched comparison")
