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
_HOOK = ContextVar("pre_submit_recovery_hook", default=None)
MARKER = "## Research diagnostic progress recovery"


@contextmanager
def progress_mode(mode):
    if mode not in MODES:
        raise ValueError("Unknown progress recovery mode")
    token = _MODE.set(mode)
    hook_token = _HOOK.set(None)
    try:
        yield
    finally:
        _HOOK.reset(hook_token)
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
    submit. New internal actions can change the diagnostic context but do
    not supply evidence. Repeating the same internal action before a new
    receipt is detected separately from an unsuccessful tool request.
    Unparsed invalid outputs are separately flagged as format recovery.
    """
    seen_receipts = set()
    attempts = {}
    internal_attempts = {}
    malformed = 0
    last = None
    for step in history:
        kind = _field(step, "action_type")
        name = _field(step, "action_name")
        if name == "Submit" or kind == "submit":
            return None
        ident = _identity(step)
        if kind == "internal":
            attempts, malformed, last = {}, 0, None
            # Internal symptom selection may legitimately change context,
            # but selecting the same graph again cannot create evidence.
            if ident is not None:
                internal_attempts[ident] = internal_attempts.get(ident, 0) + 1
                if internal_attempts[ident] >= 2:
                    last = {"reason": "repeated_internal_action_without_new_receipt",
                            "attempts": internal_attempts[ident], "identity": ident}
            continue
        raw = _field(step, "observation")
        if kind == "tool" and ident is not None and not _field(step, "error") and response_status(raw) == "observed":
            receipt = (ident, json.dumps(raw, ensure_ascii=False, sort_keys=True))
            if receipt not in seen_receipts:
                seen_receipts.add(receipt)
                attempts, internal_attempts, malformed, last = {}, {}, 0, None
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
    elif event["reason"] == "repeated_internal_action_without_new_receipt":
        advice = ("An internal diagnostic action repeated without new observed evidence. "
                  "Internal symptom/skill selection changes the diagnostic context; it is not a tool observation. "
                  "Use the already selected diagnostic graph and the current evidence instead of selecting "
                  "the same graph again. Switch to a different graph only if observations justify that change. "
                  "Prefer a registered, scoped evidence read that can discriminate the remaining hypotheses, "
                  "or use the existing Submit protocol if the current evidence supports a diagnosis.")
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


def bind_recovery_hook(factory):
    """Bind actual dispatch-local hook; the model reads its current registry and budget.

    A prompt builder may use a copied state or filtered history. Use the model's
    actual state instead, and never persist an offer between model requests.
    """
    def create(*args, **kwargs):
        hook = factory(*args, **kwargs)
        if current_mode() == "planned_guidance":
            if _HOOK.get() is not None:
                raise RuntimeError("Multiple recovery hooks in one dispatch")
            _HOOK.set(hook)
        return hook
    return create


def current_recovery_offer(state):
    hook = _HOOK.get()
    if hook is None:
        return {"status": "no_current_advisor_offer", "eligible": 0}
    from advisor_plan import current_choices
    from cdea import remaining_tools
    remaining = remaining_tools(hook.tools)
    if remaining <= 0:
        return {"status": "no_tool_budget", "eligible": 0}
    planned = current_choices(state, hook.registry, remaining)
    return plan_recovery_offer(state, planned, hook.registry, remaining,
                               hook.settings.acquisition)
