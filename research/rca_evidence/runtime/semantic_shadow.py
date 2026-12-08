"""Explicitly scoped shadow comparison; never alters the native gate.

One run owns one shared budget model. Identical packets (including failed
attempts) are not dispatched again. No session means no provider calls.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import json

from performance_semantic_review import prepare_packet, review_prompt, validate_response

_ACTIVE = ContextVar("performance_semantic_shadow", default=None)


@contextmanager
def semantic_shadow():
    if _ACTIVE.get() is not None:
        raise ValueError("Nested semantic shadow sessions are not allowed")
    session = {"model": None, "cache": {}}
    token = _ACTIVE.set(session)
    try:
        yield
    finally:
        _ACTIVE.reset(token)


def bind_model(model):
    session = _ACTIVE.get()
    if session is not None:
        if session["model"] is not None:
            raise ValueError("Semantic shadow session must own exactly one budget model")
        session["model"] = model


def assess_shadow(state, ledger, candidate, info, *, remaining_models, review_tokens):
    session = _ACTIVE.get()
    if session is None:
        return None
    if info.get("validator") != "snapshot_performance_context":
        return None
    prepared = prepare_packet(ledger, candidate, info)
    packet = prepared["packet"]
    result = {"status": prepared["status"], "native_acceptance_authorized": False,
              "model_calls": 0}
    if packet is None:
        return result
    key = packet["packet_id"]
    result["packet_id"] = key
    model = session["model"]
    if model is None or model.state is not state:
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
    row = model.request_semantic(review_prompt(packet), key, review_tokens)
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
        verified = validate_response(packet, response)
        if verified is None:
            result["status"] = "semantic_review_invalid_response"
        else:
            result.update(verified)
    # An assessment of stale observations is not reusable as current evidence.
    current = prepare_packet(ledger, candidate, info)["packet"]
    if current is None or current["packet_id"] != key:
        result = dict(result, status="semantic_review_evidence_changed")
        result.pop("comparative_verdict", None)
    cache[key] = deepcopy(result)
    return result
