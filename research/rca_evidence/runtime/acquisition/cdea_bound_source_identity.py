"""Bounded CDEA object prerequisite after a completed native source batch.

A manifest can establish application identity for comparison, not a mechanism
or a causal link. Only actual visible receipts from this native boundary count.
"""
from advisor_plan import admit_read_batch
from asrs_code_defect import CAUSES, app_binding, code_conditions
from cdea_actions import validated_arguments
from code_semantic_review import effect_context
from native_semantic_acquisition import scoped_effect_inquiries
from observation_helpers import action_key
from performance_code_scope import ledger_source_scope


def complete_visible_source_identity(acquisition, *, fresh_records, visible_refs,
                                     request_step, remaining_models):
    l = acquisition.ledger
    if not l.entries or not fresh_records:
        return
    last = l.entries[-1]
    ref = last["step"]
    app = last["args"].get("app_name")
    if (type(ref) is not int or ref >= 0 or last["tool"] != "GetSourceCode"
            or last["status"] != "observed" or last.get("error")
            or not isinstance(app, str) or not app):
        return
    if not any(r.get("acquisition_scope") == "semantic_comparison_input_not_causal_proof"
               and (r.get("read") or {}).get("receipt") == last for r in fresh_records):
        return
    # A later duplicate must not be mistaken for the first completion.
    if any(e["tool"] == "GetSourceCode" and e["args"] == last["args"]
           and e["status"] == "observed" and not e.get("error") for e in l.entries[:-1]):
        return
    visible_refs = frozenset(visible_refs)
    scope = ledger_source_scope(l, app)
    source_refs = set(scope.get("source_refs", ()))
    listing_refs = set(scope.get("listing_refs", ()))
    if (scope["status"] != "all_listed_sources_observed" or not listing_refs
            or ref not in source_refs):
        return
    if app_binding(l, app)[0].verdict.value != "unknown":
        return
    effects = effect_context(l, app)
    effect_refs = {e["ref"] for e in effects["effects"] if e.get("effect_eligible") is True}
    if (effects["status"] != "positive_scoped_effect" or not effect_refs
            or not (source_refs | listing_refs | effect_refs) <= visible_refs):
        return

    # Legacy optional reads and all current plans have priority, including
    # independent discovery. This helper never replaces a proposed native action.
    if scoped_effect_inquiries(l) or acquisition._plan()[0] is not None:
        return

    registry = acquisition.registry
    args = validated_arguments("GetAppYAML", {"app_name": app}, registry, l.namespace)
    if args != {"app_name": app}:
        return
    sig = action_key("GetAppYAML", args)
    for e in l.entries:
        old = validated_arguments(e["tool"], e["args"], registry, l.namespace)
        if old is not None and action_key(e["tool"], old) == sig:
            return

    # Reuse the common verifier's actual admitted offer, not a generated read.
    # All public code hypotheses share this object prerequisite for this scope.
    common_offer = None
    for cause in sorted(CAUSES):
        candidate, info = code_conditions(
            l, {"root_cause": cause, "fault_object": "app/" + app}, observable=True)
        if (candidate.conditions["B"] != "unknown"
                or any(candidate.conditions[k] in {"refuted", "conflict"} for k in "MLX")):
            return
        offers = [o for o in info.get("next_checks", ()) if o.get("tool") == "GetAppYAML"
                  and o.get("arguments") == args and o.get("basis") in listing_refs
                  and o.get("basis") in visible_refs]
        if len(offers) != 1:
            return
        admitted, rejected = admit_read_batch(offers, l, registry)
        if rejected or len(admitted) != 1:
            return
        check, basis = next(iter(admitted.values()))
        if action_key(check.tool, check.arguments) != sig or not basis <= visible_refs:
            return
        if common_offer is not None and common_offer != offers[0]:
            return
        common_offer = offers[0]
    if common_offer is None:
        return

    record = {"source_step": acquisition.last_native_ref, "request_step": request_step,
              "trigger": "visible_complete_source_missing_object_identity",
              "allow_placement_continuation": False, "status": "no_admitted_read", "read": None}
    acquisition.records.append(record)
    read = acquisition._acquire(record, remaining_models, recovery=False,
                                effect_context_offers=[[common_offer]])
    rec = (read or {}).get("receipt") or {}
    observed = ((read or {}).get("status") == "read" and l.entries[-1] == rec
                and rec.get("tool") == "GetAppYAML" and rec.get("args") == args
                and rec.get("status") == "observed" and not rec.get("error"))
    binding, _ = app_binding(l, app) if observed else (None, None)
    witnessed = bool(binding and binding.verdict.value == "supported"
                     and rec["step"] in binding.positive)
    record["visible_source_identity"] = {
        "outcome": "receipt_bound_identity" if witnessed else "no_identity_effect_established",
        "identity_ref": rec["step"] if witnessed else None,
        "scope": "application_binding_only_not_mechanism_or_causality",
    }
