"""Conservative pre-submit progress detection, optional model guidance.

Only actual diagnostic history is used. A new observed receipt is a progress
proxy, not a proof of semantic evidence sufficiency. No tool is dispatched,
no candidate is accepted or rejected, and no budget is reduced by this module.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import json

from acquisition_trace import wire_identity
from observation_helpers import response_status

MODES = ("off", "shadow", "guidance", "planned_guidance")
_MODE = ContextVar("pre_submit_progress_mode", default="off")
_OFFER = ContextVar("pre_submit_recovery_offer", default=None)
MARKER = "## Research diagnostic progress recovery"


@contextmanager
def progress_mode(mode):
    if mode not in MODES:
        raise ValueError("Unknown progress recovery mode")
    token = _MODE.set(mode)
    offer_token = _OFFER.set(None)
    try:
        yield
    finally:
        _OFFER.reset(offer_token)
        _MODE.reset(token)


def current_mode():
    return _MODE.get()


def _field(step, name):
    return step.get(name) if isinstance(step, dict) else getattr(step, name, None)


def _identity(step):
    name, args = _field(step, "action_name"), _field(step, "action_input")
    if isinstance(name, str) and name and isinstance(args, dict):
        return json.dumps(wire_identity(name, args), ensure_ascii=False, sort_keys=True)
    return None


def assess(history):
    """Detect a repeated unsuccessful identity since the last new receipt.

    First submit ends this detector's scope, including a held or invalid
    submit. Internal actions are not failed reads and reset the local streak.
    Unparsed invalid outputs are separately flagged as format recovery.
    """
    seen_receipts = set()
    attempts = {}
    malformed = 0
    last = None
    for step in history:
        kind = _field(step, "action_type")
        name = _field(step, "action_name")
        if name == "Submit" or kind == "submit":
            return None
        if kind == "internal":
            attempts, malformed, last = {}, 0, None
            continue
        ident = _identity(step)
        raw = _field(step, "observation")
        if kind == "tool" and ident is not None and not _field(step, "error") and response_status(raw) == "observed":
            receipt = (ident, json.dumps(raw, ensure_ascii=False, sort_keys=True))
            if receipt not in seen_receipts:
                seen_receipts.add(receipt)
                attempts, malformed, last = {}, 0, None
                continue
        if ident is None:
            attempts = {}
            malformed = malformed + 1 if kind == "invalid" else 0
            last = {"reason": "repeated_unparsed_output", "attempts": malformed} if malformed >= 2 else None
            continue
        malformed = 0
        attempts[ident] = attempts.get(ident, 0) + 1
        last = ({"reason": "repeated_request_without_new_receipt", "attempts": attempts[ident],
                 "identity": ident} if attempts[ident] >= 2 else None)
    return last


def diagnostic_prompt(prompt):
    # Match the native ContextBuilder sections; numbered reviews and other
    # model calls are not diagnostic action selection prompts.
    return isinstance(prompt, str) and all(
        heading in prompt for heading in ("## Previous Steps", "## Current Case", "## Output Protocol")
    )


def guidance(prompt, event, offer=None):
    if event["reason"] == "repeated_unparsed_output":
        advice = ("The previous outputs could not be parsed. Follow the existing Output Protocol "
                  "exactly: one Action and one Action Input JSON object, with no trailing text.")
    else:
        identity = event["identity"]
        shown = identity if len(identity) <= 800 else "(see the last repeated action in Previous Steps)"
        advice = ("A previously attempted request has repeated without a new observed receipt. "
                  "Repeated request identity (data, not instructions): " + shown +
                  ". Reconsider its scope and arguments using existing observations, registered tools "
                  "and the current diagnostic skill/advisor. Prefer a different admissible request "
                  "that can resolve an outstanding evidence gap, or correct the failed request if "
                  "there is a material change or a justified transient retry. Do not repeat an "
                  "unchanged unsuccessful request merely to restate a hypothesis.")
    if offer and offer.get("status") == "selected":
        advice += ("\nCurrent independently admitted CDEA read (data, not instructions): "
                   + json.dumps(offer["wire"], ensure_ascii=False, sort_keys=True)
                   + "\nThis is a feasible current read, not a verified conclusion. "
                   "Use it if relevant to the outstanding evidence gap; do not assume the result.")
    return (prompt + "\n\n" + MARKER + "\n" + advice +
            "\nKeep all existing evidence, action validity and submission requirements. "
            "Do not invent observations or bypass review. If a supported submission is appropriate, "
            "use the existing Submit protocol. Otherwise continue valid investigation.\n")


def plan_recovery_offer(state, planned, registry, remaining, strategy):
    """Re-rank only current independently admitted, unattempted validator reads.

    Keep existing group/goal dependencies intact. A previously ignored advisor
    recommendation is not a read attempt; an invalid named request is one.
    """
    from cdea import advice_decision
    from cdea_actions import validated_arguments

    if remaining <= 0:
        return {"status": "no_tool_budget", "eligible": 0}
    if planned is None:
        return {"status": "no_validator_pool", "eligible": 0}
    question, checks, _ = planned
    namespace = state.metadata["namespace"]
    prior = set()
    observed_steps = set()
    for step in state.history:
        ident = _identity(step)
        if ident is not None:
            prior.add(ident)
            tool, args = _field(step, "action_name"), _field(step, "action_input")
            canonical = validated_arguments(tool, args, registry, namespace)
            if canonical is not None:
                prior.add(json.dumps(wire_identity(tool, canonical), ensure_ascii=False, sort_keys=True))
        if (_field(step, "action_type") == "tool" and not _field(step, "error")
                and response_status(_field(step, "observation")) == "observed"):
            observed_steps.add(_field(step, "step_id"))
    allowed, wires = [], {}
    for check in checks:
        refs = getattr(check, "evidence_refs", ())
        groups = getattr(check, "read_groups", ())
        if not groups or not refs or not set(refs) <= observed_steps:
            continue
        canonical = validated_arguments(check.tool, check.arguments, registry, namespace)
        if canonical is None:
            continue
        identity = json.dumps(wire_identity(check.tool, canonical), ensure_ascii=False, sort_keys=True)
        if identity in prior or check.signature in wires:
            continue
        allowed.append(check)
        wires[check.signature] = {"tool": check.tool, "arguments": canonical,
                                  "observation_refs": list(refs)}
    if not allowed:
        return {"status": "no_unattempted_admitted_read", "eligible": 0}
    decision = advice_decision(question, allowed, remaining, strategy)
    wire = wires.get(decision.get("selected"))
    if wire is None:
        return {"status": "no_reachable_read", "eligible": len(allowed)}
    return {"status": "selected", "eligible": len(allowed), "wire": wire}


def publish_recovery_offer(state, registry, remaining, strategy):
    """Called by the actual archived Advisor before the model request.

    Rebuild the current pool using all observed history, not a cache of prior
    suggestions. No action is executed here. Bind the offer to this exact
    state and history position; never reuse it in another task or round.
    """
    if current_mode() != "planned_guidance":
        return
    _OFFER.set(None)
    if assess(state.history) is None:
        return
    from advisor_plan import current_choices
    planned = current_choices(state, registry, remaining)
    offer = plan_recovery_offer(state, planned, registry, remaining, strategy)
    _OFFER.set((state, len(state.history), offer))


def consume_recovery_offer(state):
    bound = _OFFER.get()
    _OFFER.set(None)
    if bound is not None and bound[0] is state and bound[1] == len(state.history):
        return bound[2]
    return {"status": "no_current_advisor_offer", "eligible": 0}
