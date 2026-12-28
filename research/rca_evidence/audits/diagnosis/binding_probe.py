"""Opt-in development probe. Imported only by isolated replay and tests."""
from advisor_plan import admit_read_batch
from cdea_actions import condition_targets
from diagnostic_effect import attach_action_feedback
from native_cdea_acquisition import new_native_receipt


def binding_choices(ledger, registry, step):
    """Recompute the live object obligation from validator offers, never stale work."""
    if not ledger.entries or not step or step.action_type != "tool":
        return {}
    last = ledger.entries[-1]
    if (last["step"] != step.step_id or last["step"] <= 0 or last["error"]
            or last["status"] != "observed" or not new_native_receipt(ledger, registry)):
        return {}
    return scope_choices(ledger, registry, last)


def scope_choices(ledger, registry, last):
    app = last["args"].get("app_name")
    if not isinstance(app, str) or not app:
        return {}
    obj = "app/" + app
    choices = {}
    for candidate, info in ledger.evaluated:
        h = candidate.identity
        if h.partition("@")[2] != obj:
            continue
        v = ledger.state["V"].get(h, {})
        if "conflict" in v.values() or v.get("B") == "refuted":
            return {}
        if (v.get("B") != "unknown" or "refuted" in (v.get("M"), v.get("L"))
                or tuple(condition_targets(info)) != ("B",)):
            continue
        for group in info.get("advisor_read_alternatives", []):
            if len(group) != 1 or group[0] not in info.get("next_checks", []):
                continue
            offer = group[0]
            admitted, rejected = admit_read_batch([offer], ledger, registry)
            if rejected or len(admitted) != 1:
                continue
            (sig, (check, refs)), = admitted.items()
            names = {check.arguments.get(k) for k in ("app_name","name") if k in check.arguments}
            if names != {app} or check.arguments.get("namespace", ledger.namespace) != ledger.namespace:
                continue
            _, hypotheses, basis = choices.setdefault(sig, (check, set(), set()))
            hypotheses.add(h)
            basis.update(refs)
    return choices


def wrap(ordinary, events, reverse=False):
    def acquire(agent, history, remaining, decision):
        ledger = agent.ledger
        n = len(ledger.entries)
        previous = ordinary(agent, history, remaining, decision)
        if (previous is not None or decision["mode"] != "ordinary"
                or len(ledger.entries) != n or not history):
            return previous
        choices = binding_choices(ledger, agent.registry, history[-1])
        if not choices:
            return previous
        return dispatch_binding(agent, remaining, choices, history[-1].step_id, events, reverse)
    return acquire


def dispatch_binding(agent, remaining, choices, anchor, events, reverse=False):
    ledger = agent.ledger
    # Sensitivity analysis reverses only the tie order, not eligibility.
    sig = sorted(choices, reverse=reverse)[0]
    check, hypotheses, refs = choices[sig]
    record = dict(source_step=anchor, trigger="independent_binding_probe",
                  selected_signature=sig, allow_placement_continuation=False,
                  selected_basis=dict(declared_tests=["B"], basis_refs=sorted(refs | {anchor}),
                      candidate_obligations=[dict(candidate=h, condition="B")
                                             for h in sorted(hypotheses)]),
                  status="selected", read=None)
    agent.records.append(record)
    events.append(record)
    read = agent._dispatch(record, remaining, dict(tool=check.tool, arguments=check.arguments))
    if read is None:
        return None
    record.update(status=read["status"], read=read)
    attach_action_feedback(record, ledger)
    return read
