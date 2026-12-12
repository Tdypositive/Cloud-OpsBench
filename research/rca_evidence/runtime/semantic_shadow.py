"""Explicitly scoped shadow comparison; never alters the native gate.

A run may expose multiple views of one shared budget journal. Identical packets (including failed
attempts) are not dispatched again. No session means no provider calls.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import json

from performance_semantic_review import prepare_packet, review_prompt
from semantic_response_normalization import normalize_response
from semantic_partial_evidence import inspect_partial

_ACTIVE = ContextVar("performance_semantic_shadow", default=None)


@contextmanager
def semantic_shadow():
    if _ACTIVE.get() is not None:
        raise ValueError("Nested semantic shadow sessions are not allowed")
    session = {"models": [], "cache": {}}
    token = _ACTIVE.set(session)
    try:
        yield
    finally:
        _ACTIVE.reset(token)


def shadow_enabled():
    return _ACTIVE.get() is not None


def bind_model(model):
    session = _ACTIVE.get()
    if session is not None:
        session["models"].append(model)


def shared_model(session, state, remaining_models, *, owner=None, review=None):
    """Resolve after the archived runtime has finished constructing views.

    A diagnostic owner must match the live state, shared remaining count,
    and existing canonical journal. Review views may alias its records,
    but independent counters cannot silently be used for another request.
    """
    candidates = []
    for model in session["models"]:
        if model.state is not state or model.control or model.journal.name != "model.jsonl":
            continue
        if state.max_steps - len(model.records) < remaining_models:
            continue
        try:
            rows = [json.loads(line) for line in model.journal.read_text(encoding="utf-8").splitlines()]
        except FileNotFoundError:
            rows = []
        except (OSError, ValueError):
            continue
        if rows == model.records:
            candidates.append(model)
    if not candidates:
        return None
    first = candidates[0]
    if any(m.records is not first.records or m.journal != first.journal
           for m in candidates[1:]):
        return None
    if owner is not None or review is not None:
        # The native diagnostic and review SDK shims intentionally differ:
        # their token limits differ. Use only the explicitly supplied review
        # view, never infer a preferred SDK from construction order.
        if not any(m is owner for m in candidates) or not any(m is review for m in candidates):
            return None
        if owner.state.max_steps - len(owner.records) != remaining_models:
            return None
        return review
    if any(m.sdk is not first.sdk for m in candidates[1:]):
        return None
    return first


def assess_shadow(state, ledger, candidate, info, *, remaining_models, review_tokens, owner=None, review=None, source_hypothesis=False,bounded_code_review=False,selective=False):
    if type(bounded_code_review) is not bool:
        raise ValueError("Expected boolean bounded code review option")
    session = _ACTIVE.get()
    if session is None:
        return None
    domain=info.get("validator")
    if domain=="snapshot_code_defect_context":
        from code_semantic_review import prepare_packet as prepare,review_prompt as prompt
        from semantic_response_normalization import normalize_code_response as validate
    elif domain=="snapshot_performance_context":
        prepare,prompt,validate=prepare_packet,review_prompt,normalize_response
    else:
        return None
    prepared = prepare(ledger, candidate, info)
    if (source_hypothesis and domain=="snapshot_code_defect_context"
            and prepared["status"]=="no_positive_scoped_effect"
            and not info.get("next_checks") and not info.get("semantic_source_checks")):
        from code_semantic_review import prepare_packet as prepare_code
        def prepare(ledger,candidate,info):
            return prepare_code(ledger,candidate,info,source_only=True)
        prepared=prepare(ledger,candidate,info)
    packet = prepared["packet"]
    result = {"status": prepared["status"], "native_acceptance_authorized": False,
              "model_calls": 0}
    if packet is None:
        return result
    if selective and domain=="snapshot_code_defect_context":
        from asrs_selective import code_prompt as prompt, code_response as validate, PROMPT
        result["prompt_policy"]=PROMPT
    elif bounded_code_review and packet.get("schema")=="code_comparison_v2":
        from bounded_code_review import review_prompt as prompt, POLICY
        result["prompt_policy"]=POLICY
    key = packet["packet_id"]
    result["packet_id"] = key
    model = shared_model(session, state, remaining_models, owner=owner, review=review)
    if model is None:
        return dict(result, status="shared_model_binding_unverified")
    cache = session["cache"]
    if key in cache:
        return dict(deepcopy(cache[key]), model_calls=0, reused=True)
    if remaining_models <= 0 or len(model.records) >= model.state.max_steps:
        return dict(result, status="semantic_review_budget_exhausted")
    if type(review_tokens) is not int or review_tokens <= 0:
        return dict(result, status="invalid_review_token_limit")
    # Reserve the identity before dispatch; do not retry a failed/uncertain
    # request under the same packet identity.
    cache[key] = dict(result, status="semantic_review_dispatch_unresolved")
    before = len(model.records)
    row = model.request_semantic(prompt(packet), key, review_tokens)
    result["model_calls"] = len(model.records) - before
    result["request_round"] = row["round"]
    if row.get("status") != "received":
        result["status"] = "semantic_review_provider_failure"
    elif row.get("finish_reason") != "stop":
        result["status"] = "semantic_review_incomplete_response"
    else:
        try:
            response = json.loads(row.get("text"))
        except (TypeError, json.JSONDecodeError):
            response = None
        verified = validate(packet, response)
        if verified is None:
            result["status"] = "semantic_review_invalid_response"
        else:
            result.update(verified)
        # Local observations survive an invalid global assessment but
        # cannot supply M/L/X or trigger a repeated native file read.
        partial = inspect_partial(packet, response) if domain=="snapshot_performance_context" else None
        if partial is not None:
            result["local_source_evidence"] = partial
    # An assessment of stale observations is not reusable as current evidence.
    current = prepare(ledger, candidate, info)["packet"]
    if current is None or current["packet_id"] != key:
        result = {"status":"semantic_review_evidence_changed",
                  "packet_id":key,"model_calls":result["model_calls"],
                  "request_round":result["request_round"],"native_acceptance_authorized":False}
    cache[key] = deepcopy(result)
    return result

def assess_incident(state,packet,*,remaining_models,review_tokens,owner,review,adaptive_review=False):
    from asrs_incident_bounded_review import review_prompt,validate_response
    if type(adaptive_review) is not bool:
        raise ValueError("Expected boolean adaptive review option")
    if adaptive_review:
        from asrs_adaptive_review import normalize_incident_response
        def validate_response(packet,response):
            checked,edits=normalize_incident_response(packet,response)
            return None if checked is None else dict(checked,adaptive_normalization_edits=edits)
    return _assess_incident_packet(state,packet,remaining_models=remaining_models,
        review_tokens=review_tokens,owner=owner,review=review,prompt=review_prompt,
        validate=validate_response,success_status="structurally_valid_incident_assessment")


def merged_available(packet):
    """Do not merge if the exact source was already separately reviewed."""
    session=_ACTIVE.get()
    if session is None or not isinstance(packet,dict):
        return False
    return (packet.get("packet_id") in session["cache"]
            or packet["source_context"]["packet_id"] not in session["cache"])


def assess_merged_incident(state,packet,*,remaining_models,review_tokens,owner,review):
    from merged_incident_review import review_prompt,validate_response
    if not merged_available(packet):
        return None
    return _assess_incident_packet(state,packet,remaining_models=remaining_models,
        review_tokens=review_tokens,owner=owner,review=review,prompt=review_prompt,
        validate=validate_response,success_status="structurally_valid_merged_assessment")


def _assess_incident_packet(state,packet,*,remaining_models,review_tokens,owner,review,prompt,validate,success_status,joint=False):
    """One charged incident comparison, cached by immutable packet identity.

    Reserve a model request for the existing numbered review. Transport and
    format failures are never treated as negative evidence or retried.
    """
    if not isinstance(packet,dict) or not (packet.get("incident",{}).get("incident_path_witnesses") if joint else packet.get("incident_path_witnesses")):
        return None
    session=_ACTIVE.get()
    if session is None:
        return None
    key=packet["packet_id"]
    result={"status":"shared_model_binding_unverified","packet_id":key,
            "native_acceptance_authorized":False,"model_calls":0}
    model=shared_model(session,state,remaining_models,owner=owner,review=review)
    if model is None:
        return result
    cache=session["cache"]
    if key in cache:
        return dict(deepcopy(cache[key]),model_calls=0,reused=True)
    minimum=1 if joint else 2
    if remaining_models<minimum or model.state.max_steps-len(model.records)<minimum:
        return dict(result,status="semantic_review_budget_exhausted")
    if type(review_tokens) is not int or review_tokens<=0:
        return dict(result,status="invalid_review_token_limit")
    cache[key]=dict(result,status="semantic_review_dispatch_unresolved")
    before=len(model.records)
    row=model.request_semantic(prompt(packet),key,review_tokens)
    result.update(model_calls=len(model.records)-before,request_round=row["round"])
    if row.get("status")!="received":
        result["status"]="semantic_review_provider_failure"
    elif row.get("finish_reason")!="stop":
        result["status"]="semantic_review_incomplete_response"
    else:
        try:
            response=json.loads(row.get("text"))
        except (TypeError,ValueError):
            response=None
        checked=validate(packet,response)
        if checked is None:
            result["status"]="semantic_review_invalid_response"
        else:
            result.update(checked,status=success_status)
    cache[key]=deepcopy(result)
    return result


def assess_joint_terminal(state,packet,*,remaining_models,review_tokens,owner,review):
    from joint_terminal_review import prompt,validate
    return _assess_incident_packet(state,packet,remaining_models=remaining_models,
        review_tokens=review_tokens,owner=owner,review=review,prompt=prompt,
        validate=validate,success_status="structurally_valid_joint_assessment",joint=True)
