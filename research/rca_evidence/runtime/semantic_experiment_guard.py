"""Validate the separate semantic experiment arm before official scoring.

A semantic-qualified accepted trace must retain its original stalled gate,
validated comparative review and charged request. A selective stop must
reproduce the local gate or a complete comparison in place of numbered review.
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
    policy=execution.get("asrs_policy_version","observable_semantic_assisted_v1")
    from asrs_selective import POLICY
    selective=policy==POLICY
    ranked_policies={POLICY,"ranked_observable_v1","adaptive_observable_v1","joint_observable_v1","bounded_observable_v1"}
    bounded=selective or policy=="bounded_observable_v1"
    joint_mode=selective or policy in {"joint_observable_v1","bounded_observable_v1"}
    adaptive=selective or policy in {"adaptive_observable_v1","joint_observable_v1","bounded_observable_v1"}
    if policy not in {"observable_semantic_assisted_v1",*ranked_policies}:
        raise ValueError("Unknown frozen ASRS policy marker")
    if policy in ranked_policies and (mode!="assisted" or result.get("asrs_policy_version")!=policy):
        raise ValueError("Ranked ASRS execution marker mismatch")
    if policy not in ranked_policies and result.get("asrs_policy_version") in ranked_policies:
        raise ValueError("Unexpected ranked ASRS result")
    for event in events:
        if "selective_stop" in event and (not selective or event is not events[-1] or result.get("status")!="accept"):
            raise ValueError("Selective stop outside assigned terminal policy")
        assessments=[event.get("performance_semantic_shadow"),(event.get("competitive_comparison") or {}).get("assessment")]
        if not bounded and any(isinstance(a,dict) and a.get("prompt_policy") is not None for a in assessments):
            raise ValueError("Bounded prompt outside frozen policy")
        if not joint_mode and "joint_terminal_review" in event:
            raise ValueError("Joint review outside frozen policy")
        if not adaptive and (event.get("review_waiver") is not None or
                "adaptive_normalization_edits" in (event.get("bounded_incident_review") or {})):
            raise ValueError("Adaptive review outside its frozen policy")
        active=event.get("experimental_stop_policy")
        if event.get("asrs_policy")=="observable_sufficient":
            if ((mode=="assisted" and active!=policy) or
                    (mode=="shadow" and active in {"observable_semantic_assisted_v1",*ranked_policies})):
                raise ValueError("Semantic policy marker does not match assigned mode")
        if mode!="assisted" and "native_gate_before_semantic" in event:
            raise ValueError("Shadow arm activated semantic stopping")
    if result.get("status")!="accept":
        return
    if not events:
        raise ValueError("Accepted semantic experiment lacks stopping event")
    event=events[-1]
    gate=event.get("asrs_decision",{})
    if "selective_stop" in event:
        return verify_selective(path,event,result)
    if selective and not event.get("review_attempts") and not event.get("review_waiver") and not event.get("joint_terminal_review"):
        raise ValueError("Missing selective stop receipt")
    if event.get("review_waiver") is not None:
        if not adaptive:
            raise ValueError("Review waiver outside its frozen policy")
        return verify_program_verified(path,event,result,policy=policy)
    if adaptive and gate.get("qualification")=="strict_global_exclusion" and not event.get("review_attempts"):
        raise ValueError("Missing strict stop waiver or final review")
    from code_semantic_review import QUALIFICATION as CODE_QUALIFICATION
    from asrs_incident_bounded_review import QUALIFICATION as INCIDENT_QUALIFICATION
    from asrs_ranked_stop import QUALIFICATION as RANKED_QUALIFICATION
    if "joint_terminal_review" in event and gate.get("qualification")!=INCIDENT_QUALIFICATION:
        raise ValueError("Joint review used outside its allowed incident qualification")
    if gate.get("qualification")==RANKED_QUALIFICATION:
        if policy not in ranked_policies:
            raise ValueError("Ranked submission outside its frozen policy")
        return verify_incident_result(path,mode,event,ranked_mode=True,adaptive=adaptive,selective=selective)
    if gate.get("qualification")==INCIDENT_QUALIFICATION:
        return verify_incident_result(path,mode,event,adaptive=adaptive,joint_mode=joint_mode,selective=selective)
    if gate.get("qualification")==CODE_QUALIFICATION:
        return verify_code_result(path,mode,event,bounded=bounded,selective=selective)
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


def verify_code_result(path,mode,event,*,bounded=False,selective=False):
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
    if selective:
        from asrs_selective import code_prompt as review_prompt, code_response as validate_response, PROMPT
        if review.get("prompt_policy")!=PROMPT:
            raise ValueError("Selective prompt identity mismatch")
    elif bounded:
        from bounded_code_review import review_prompt, POLICY
        if review.get("prompt_policy")!=POLICY:
            raise ValueError("Missing bounded code prompt identity")
    if sha256(review_prompt(packet).encode()).hexdigest()!=row.get("prompt_sha256"):
        raise ValueError("Code semantic request is not the frozen evidence packet")
    checked=validate_response(packet,json.loads(row["text"]))
    if (checked is None or any(review.get(k)!=v for k,v in checked.items())
            or packet_qualification(packet,checked,candidate).get("qualified") is not True):
        raise ValueError("Code semantic response is not a valid matched comparison")

def verify_incident_result(path,mode,event,*,ranked_mode=False,adaptive=False,joint_mode=False,selective=False):
    """Replay charged source and incident comparisons from original receipts.

    The additional qualification is an observed association, not independent
    runtime execution or global exclusion. Original scorer remains unchanged.
    """
    from hashlib import sha256
    from types import SimpleNamespace
    from evidence_ledger import EvidenceLedger
    from asrs_code_defect import code_conditions
    from code_semantic_review import prepare_packet,review_prompt as source_prompt
    from semantic_response_normalization import normalize_code_response
    from asrs_incident_bounded_review import (acceptance_input,acceptance_qualified,
        review_prompt,validate_response,QUALIFICATION)
    gate=event.get("asrs_decision",{})
    before=event.get("native_gate_before_semantic",{})
    proposed=gate.get("proposed")
    source=event.get("performance_semantic_shadow") or {}
    incident=event.get("bounded_incident_review") or {}
    lead=event.get("lead_candidate") or {}
    attempts=event.get("review_attempts") or []
    joint=event.get("joint_terminal_review")
    transitions=[t.get("action") for t in event.get("stop_transitions",[])]
    if joint is not None:
        final_contract=(joint_mode and not ranked_mode and not attempts
            and event.get("review_phase")=="joint_incident_final" and transitions[-2:]==["joint_review","accept"])
    else:
        final_contract=bool(attempts and transitions[-2:]==["review","accept"])
    import asrs_ranked_stop as ranked
    qualification=ranked.QUALIFICATION if ranked_mode else QUALIFICATION
    terminal="best_supported_draft" if ranked_mode else "resolved_observable_incident"
    reason="ranked_incident_draft" if ranked_mode else "observable_incident_assisted"
    if (mode!="assisted" or gate.get("decision")!="accept"
            or gate.get("qualification")!=qualification
            or gate.get("terminal_status")!=terminal
            or gate.get("reason")!=reason
            or gate.get("eligible")!=[proposed] or event.get("decision")!="accept"
            or event.get("verification")!=qualification or event.get("strict_followups")!=[]
            or before.get("proposed")!=proposed or before.get("conditions")!=gate.get("conditions")
            or proposed!=str(lead.get("root_cause"))+"@"+str(lead.get("fault_object"))
            or event.get("verdict")!="supported" or not event.get("evidence")
            or lead!=event.get("reviewed_candidate") or not final_contract):
        raise ValueError("Incident acceptance lacks matching fresh-draft final review")
    trace=json.loads((path/"trace.json").read_text(encoding="utf-8"))
    ledger=EvidenceLedger(trace["metadata"]["namespace"])
    for row in json.loads((path/"observations.json").read_text(encoding="utf-8")):
        if sha256(row["observation"].encode()).hexdigest()!=row["observation_sha256"]:
            raise ValueError("Incident observation changed")
        ledger.append(SimpleNamespace(step_id=row["step"],action_name=row["tool"],
            action_input=row["arguments"],observation=row["observation"],error=row["error"]))
    candidate,info=code_conditions(ledger,lead,observable=True)
    if dict(candidate.conditions)!=gate.get("conditions",{}).get(proposed):
        raise ValueError("Incident acceptance changed independent conditions")
    merged=event.get("merged_incident_review")
    if merged is not None:
        if joint is not None:
            raise ValueError("Joint review cannot reuse merged receipt")
        if ranked_mode:
            raise ValueError("Ranked submission requires its own charged comparison")
        from merged_incident_review import prepare as prepare_merged,review_prompt as merged_prompt,validate_response as validate_merged
        reach=event.get("post_discrimination_reachability") or event.get("native_gap_reachability")
        packet=prepare_merged(ledger,candidate,info,before,event.get("runtime_plan"),reach,
            symptom=trace["metadata"].get("query"),strict_followups=[])["packet"]
        if (packet is None or merged.get("packet_id")!=packet["packet_id"]
                or type(merged.get("request_round")) is not int
                or event.get("performance_semantic_shadow") is not None
                or event.get("bounded_incident_review") is not None):
            raise ValueError("Missing or ambiguous merged comparison identity")
        journal=[json.loads(line) for line in (path/"model.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        matches=[r for r in journal if r.get("round")==merged["request_round"]]
        if (len(matches)!=1 or matches[0].get("request_kind")!="performance_semantic_shadow"
                or matches[0].get("packet_id")!=packet["packet_id"]
                or matches[0].get("status")!="received" or matches[0].get("finish_reason")!="stop"
                or sha256(merged_prompt(packet).encode()).hexdigest()!=matches[0].get("prompt_sha256")):
            raise ValueError("Missing charged merged review")
        checked=validate_merged(packet,json.loads(matches[0]["text"]))
        if (checked is None or not checked["eligible_for_bounded_decision_study"]
                or any(merged.get(k)!=v for k,v in checked.items())):
            raise ValueError("Merged source and incident assessments could not be replayed")
        rounds=[a.get("model_call") for a in attempts]
        if not all(type(r) is int for r in rounds) or not merged["request_round"]<min(rounds):
            raise ValueError("Merged and final review request order invalid")
        return
    source_packet=prepare_packet(ledger,candidate,info,source_only=True)["packet"]
    journal=[json.loads(line) for line in (path/"model.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    def charged(packet,assessment,prompt):
        if packet is None or assessment.get("packet_id")!=packet["packet_id"] or type(assessment.get("request_round")) is not int:
            raise ValueError("Missing incident comparison packet")
        matches=[r for r in journal if r.get("round")==assessment["request_round"]]
        if (len(matches)!=1 or matches[0].get("request_kind")!="performance_semantic_shadow"
                or matches[0].get("packet_id")!=packet["packet_id"]
                or matches[0].get("status")!="received" or matches[0].get("finish_reason")!="stop"
                or sha256(prompt(packet).encode()).hexdigest()!=matches[0].get("prompt_sha256")):
            raise ValueError("Missing charged incident comparison response")
        return json.loads(matches[0]["text"])
    if selective:
        from asrs_selective import code_prompt as source_prompt, code_response as normalize_code_response, PROMPT
        if source.get("prompt_policy")!=PROMPT:
            raise ValueError("Selective source prompt identity mismatch")
    checked_source=normalize_code_response(source_packet,charged(source_packet,source,source_prompt))
    if checked_source is None or any(source.get(k)!=v for k,v in checked_source.items()):
        raise ValueError("Source mechanism comparison was not replayed")
    reach=event.get("post_discrimination_reachability") or event.get("native_gap_reachability")
    packet=acceptance_input(ledger,candidate,info,before,event.get("runtime_plan"),source,reach,
        symptom=trace["metadata"].get("query"),strict_followups=[],best_effort=ranked_mode)["packet"]
    if joint is not None:
        from joint_terminal_review import from_numbered,prompt as joint_prompt,validate as validate_joint,parse_final
        from adapters import engine
        from native_main_experiment import ROOT
        draft=event.get("draft")
        final=trace["steps"][-1]
        if (not isinstance(draft,dict) or final.get("action_type")!="submit"
                or final.get("step_id")!=event.get("round") or final.get("action_input")!=draft
                or json.loads(trace["final_answer"])!=draft):
            raise ValueError("Joint review is not bound to the final native draft")
        with engine(ROOT):
            from numbered_review import ReviewPacket
            numbered=ReviewPacket.from_draft(ledger,draft)
            combined=from_numbered(packet,numbered,trace["question"])
            checked=validate_joint(combined,charged(combined,joint,joint_prompt))
            parsed=parse_final(numbered,checked)
        if (checked is None or parsed is None or joint.get("status")!="structurally_valid_joint_assessment"
                or any(joint.get(k)!=v for k,v in checked.items()) or incident!=checked["incident"]
                or event.get("verdict")!=parsed["verdict"] or event.get("evidence")!=parsed["evidence"]
                or numbered.candidates[parsed["candidate_id"]]!=lead
                or not source["request_round"]<joint["request_round"]):
            raise ValueError("Joint incident and final checks failed charged-response replay")
        return
    raw=charged(packet,incident,review_prompt)
    if adaptive:
        from asrs_adaptive_review import normalize_incident_response
        checked,edits=normalize_incident_response(packet,raw)
        if checked is not None:
            checked=dict(checked,adaptive_normalization_edits=edits)
    else:
        checked=validate_response(packet,raw)
    qualified=(ranked.qualified(packet,incident) if ranked_mode else acceptance_qualified(packet,incident))
    if (checked is None or any(incident.get(k)!=v for k,v in checked.items()) or not qualified):
        raise ValueError("Incident association comparison was not replayed")
    if ranked_mode:
        expected={"candidate":proposed,"conditions":dict(candidate.conditions),
                  "confirmed":False,"packet_id":packet["packet_id"]}
        grade=event.get("terminal_evidence_assessment") or {}
        if (event.get("ranked_submission")!=expected
                or event.get("ranking_verdict")!="best_supported"
                or grade.get("official_outcome")!="ranked_submission"
                or grade.get("native_acceptance_authorized") is not False):
            raise ValueError("Ranked submission qualification or uncertainty marker missing")
    rounds=[a.get("model_call") for a in attempts]
    if (not all(type(r) is int for r in rounds)
            or not source["request_round"]<incident["request_round"]<min(rounds)):
        raise ValueError("Incident comparison and final review request order invalid")


def verify_program_verified(path,event,result,*,policy="adaptive_observable_v1"):
    """Replay the strict independent gate against raw archived observations.

    A claimed waiver cannot itself establish evidence sufficiency. Require
    the native final draft, no fresh acquisition, exact policy, and a
    second deterministic evaluation of the same candidate universe.
    """
    from hashlib import sha256
    from types import SimpleNamespace
    from asrs_adaptive_review import strictly_qualified
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot_candidates
    from asrs_node_scope import assess_nodes
    from asrs_bounded import graded_decide
    from adapters import engine
    from native_main_experiment import ROOT
    gate=event.get("asrs_decision") or {}
    proposed=gate.get("proposed")
    lead=event.get("lead_candidate") or {}
    draft=event.get("draft") or {}
    trace=json.loads((path/"trace.json").read_text(encoding="utf-8"))
    preds=draft.get("top_3_predictions")
    if (not strictly_qualified(gate)
            or event.get("review_waiver")!={"policy":policy,"scope":"strict_program_gate_only",
                "candidate":proposed,"native_acceptance_authorized":True}
            or event.get("review_phase")!="program_verified_no_review"
            or event.get("experimental_stop_policy")!=policy
            or event.get("decision")!="accept" or event.get("verification")!="strict_global_exclusion"
            or event.get("strict_followups")!=[] or event.get("review_attempts")!=[]
            or event.get("native_gate_before_semantic") is not None
            or event.get("performance_semantic_shadow") is not None
            or (event.get("runtime_plan") or {}).get("selected") is not None
            or not event.get("stop_transitions")
            or event["stop_transitions"][-1]!={"action":"accept","reason":"program_verified_no_review",
                "minimum_tools":0,"minimum_models":0}
            or not isinstance(preds,list) or not preds
            or preds!=result.get("predictions") or json.loads(trace["final_answer"])!=draft
            or proposed!=str(preds[0].get("root_cause"))+"@"+str(preds[0].get("fault_object"))
            or proposed!=str(lead.get("root_cause"))+"@"+str(lead.get("fault_object"))):
        raise ValueError("Unverified strict program stop waiver")
    final=trace["steps"][-1]
    if (final.get("action_type")!="submit" or final.get("step_id")!=event.get("round")
            or final.get("action_input")!=draft):
        raise ValueError("Strict waiver is not bound to the final native draft")
    ledger=EvidenceLedger(trace["metadata"]["namespace"])
    for row in json.loads((path/"observations.json").read_text(encoding="utf-8")):
        if sha256(row["observation"].encode()).hexdigest()!=row["observation_sha256"]:
            raise ValueError("Strict waiver observation changed")
        ledger.append(SimpleNamespace(step_id=row["step"],action_name=row["tool"],
            action_input=row["arguments"],observation=row["observation"],error=row["error"]))
    with engine(ROOT) as runtime:
        evaluated=evaluate_snapshot_candidates(ledger,preds,runtime.component,runtime.component.load_rules(),observable=True)
        evaluated=assess_nodes(ledger,evaluated,proposed)
        replay=graded_decide(evaluated,proposed=proposed,format_valid=True,remaining_tools=0,
            remaining_models=0,observable=True)
    if not strictly_qualified(replay) or replay.get("conditions")!=gate.get("conditions"):
        raise ValueError("Strict program waiver did not reproduce from actual observations")


def verify_selective(path, event, result):
    """Rebuild the lead, deterministic gate and any charged comparison, without labels."""
    from hashlib import sha256
    from asrs_selective import (DIRECT, REUSE, PROMPT, current_identity, receipt, direct, clear,
                                code_prompt, code_response, can_reuse)
    from types import SimpleNamespace
    from adapters import engine
    from native_main_experiment import ROOT
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot_candidates
    from asrs_node_scope import assess_nodes
    from asrs_bounded import graded_decide
    from asrs_semantic_stop import assess_semantic_stop
    from performance_semantic_review import prepare_packet, review_prompt
    from semantic_response_normalization import normalize_response
    from semantic_partial_evidence import inspect_partial
    from code_semantic_review import prepare_packet as prepare_code

    def require(ok):
        if not ok:
            raise ValueError("Selective ASRS stop did not reproduce")

    trace = json.loads((path/"trace.json").read_text())
    final = trace["steps"][-1]
    draft = event.get("draft")
    proposed = current_identity(draft, event.get("lead_candidate"))
    gate = event["asrs_decision"]
    record = event["selective_stop"]
    reason = record["reason"]
    followups = event.get("strict_followups")
    refresh = event.get("binding_review_refresh")
    require(isinstance(followups,list) and (
        (not followups and refresh is None)
        or (reason==REUSE and len(followups)==1 and isinstance(refresh,dict))))
    require(proposed and proposed == gate.get("proposed") and reason in (DIRECT, REUSE)
            and event.get("decision") == gate.get("decision") == "accept"
            and event.get("verification") == gate.get("qualification")
            and event.get("review_phase") == reason and record == receipt(event, reason)
            and event.get("review_attempts") == []
            and not event.get("review_execution_failure") and not event.get("review_waiver")
            and not event.get("joint_terminal_review") and not event.get("bounded_incident_review")
            and event["runtime_plan"].get("selected") is None
            and event["stop_transitions"][-1] == dict(action="accept",reason=reason,minimum_tools=0,minimum_models=0)
            and final["action_type"] == "submit" and final["step_id"] == event["round"]
            and final["action_input"] == json.loads(trace["final_answer"]) == draft
            and result.get("predictions") == draft["top_3_predictions"])
    ledger = EvidenceLedger(trace["metadata"]["namespace"])
    for r in json.loads((path/"observations.json").read_text()):
        require(sha256(r["observation"].encode()).hexdigest() == r["observation_sha256"])
        ledger.append(SimpleNamespace(step_id=r["step"], action_name=r["tool"],
            action_input=r["arguments"], observation=r["observation"], error=r["error"]))
    with engine(ROOT) as runtime:
        rules=runtime.component.load_rules()
        def evaluated(current):
            return assess_nodes(current,evaluate_snapshot_candidates(current,result["predictions"],
                runtime.component,rules,observable=True),proposed)
        rows = evaluated(ledger)
        if followups:
            # A semantic reuse may cross one independently checked, exact
            # identity-only receipt. Rebuild the earlier verdict from its
            # own evidence prefix; never trust a logged freshness flag alone.
            from asrs_binding_review_refresh import binding_review_refresh
            readback,=followups
            entry=readback.get("receipt") or {}
            require(bool(ledger.entries) and entry==ledger.entries[-1]
                    and isinstance(readback.get("action"),dict)
                    and readback["action"].get("tool")==entry.get("tool")
                    and readback["action"].get("arguments")==entry.get("args"))
            plans=event.get("runtime_plans")
            prior=readback.get("decision_before") or {}
            current_before=event.get("native_gate_before_semantic") or {}
            action=prior.get("next_action")
            require(isinstance(plans,list) and len(plans)==2 and plans[-1]==event["runtime_plan"]
                    and bool(plans[0].get("selected")) and isinstance(action,dict)
                    and all(action.get(k)==readback["action"].get(k) for k in ("tool","arguments")))
            earlier=EvidenceLedger(ledger.namespace)
            for step in ledger.steps[:-1]:
                earlier.append(step)
            old=graded_decide(evaluated(earlier),proposed=proposed,format_valid=True,
                next_action=action,competition=plans[0].get("competition_gaps"),observable=True)
            require(all(old.get(k)==prior.get(k) for k in (
                "decision","proposed","conditions","eligible","local_bml_candidates",
                "material_rivals","unresolved_rivals","conflicting_candidates",
                "acceptance_policy","terminal_status","bounded_certificate")))
            matches=[(c,i) for c,i in rows if c.identity==proposed]
            require(len(matches)==1)
            candidate,info=matches[0]
            require(binding_review_refresh(ledger,candidate,info,current_before,followups)==refresh)
        # A validator's possible read is not always an admitted action.
        # Reconstruct observed obligations using the original planner report.
        # A direct stop must additionally reproduce without that report.
        def reproduce(report):
            return graded_decide(rows, proposed=proposed, format_valid=True,
                                 remaining_tools=0, remaining_models=0,
                                 competition=report, observable=True)
        replay = reproduce(event["runtime_plan"].get("competition_gaps"))
        if reason == DIRECT:
            require(direct(reproduce(None)))
    require(gate.get("conditions") == replay["conditions"]
            and gate.get("observable_competition") == replay.get("observable_competition"))
    if reason == DIRECT:
        require(direct(gate) and direct(replay) and "native_gate_before_semantic" not in event
                and "performance_semantic_shadow" not in event)
        return
    before = event["native_gate_before_semantic"]
    require(before["conditions"] == replay["conditions"] and before["proposed"] == proposed
            and gate["eligible"] == [proposed] and gate["terminal_status"] == "resolved_observable_semantic"
            and before.get("observable_competition") == replay.get("observable_competition")
            and clear(replay) and replay["decision"] == "abstain" and replay["terminal_status"] == "stalled")
    candidate, info = next(row for row in rows if row[0].identity == proposed)
    code = info["validator"] == "snapshot_code_defect_context"
    packet = (prepare_code if code else prepare_packet)(ledger, candidate, info)["packet"]
    journal = [json.loads(line) for line in (path/"model.jsonl").read_text().splitlines() if line.strip()]
    row = journal[-1]
    require(packet and row["round"] == record["comparison_round"] == len(journal)
            and row.get("request_kind") == "performance_semantic_shadow"
            and row["status"] == "received" and row.get("finish_reason") == "stop"
            and row["packet_id"] == packet["packet_id"] == record["packet_id"]
            and sha256((code_prompt if code else review_prompt)(packet).encode()).hexdigest() == row["prompt_sha256"])
    raw = json.loads(row["text"])
    checked = (code_response if code else normalize_response)(packet, raw)
    require(checked is not None)
    if code:
        checked["prompt_policy"] = PROMPT
    else:
        partial = inspect_partial(packet,raw)
        if partial is not None:
            checked["local_source_evidence"] = partial
    checked.update(request_round=row["round"], model_calls=1)
    require(event.get("performance_semantic_shadow") == checked)
    q = assess_semantic_stop(ledger, candidate, info, before, event["runtime_plan"], checked,
                             draft_fresh=True, remaining_models=0, selective=True)
    require(q == event.get("semantic_stop_shadow") and q["qualification"] == gate["qualification"]
            and can_reuse(before, q, checked))
