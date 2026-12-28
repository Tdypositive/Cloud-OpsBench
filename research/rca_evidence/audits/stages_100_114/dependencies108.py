"""Read-only forecasts for CDEA-03.3.1. No execution, scoring, ranking or stop authority."""

from cdea_actions import select_check, condition_targets
from cdea_candidate_sets import usable_refs
from cdea_supplement import canonical
from forecast103 import forecast


def parameter(ledger, advice, registry):
    """Adapt the frozen 103 resource relations. No guessed future identifier."""
    hint = forecast(ledger, advice)
    if not hint or not hint["relation"] or not hint["next_kind"]:
        return None
    wire = advice["packet"]["check"]
    if select_check([wire], ledger, registry)[0] != wire:
        return None
    first = canonical(wire["tool"], wire["arguments"], registry, ledger.namespace)
    if not first:
        return None
    return dict(
        action=first,
        basis=wire["basis"],
        relation=hint["relation"],
        requires="name",
        resource=hint["next_kind"],
        namespace=ledger.namespace,
    )


def composition(ledger, plan, registry):
    """An explicit validator batch can predict a possible conjunction, never its sign.

    This narrow adapter supports two independently executable observations
    on one basis. No inference from candidate multiplicity or free text.
    """
    if (
        plan.get("reason") != "selected"
        or not ledger.entries
        or (
            type(plan.get("native")) is not int
            or plan["native"] <= 0
            or plan["native"] != ledger.entries[-1]["step"]
        )
    ):
        return None
    targets, checks = plan["targets"], plan["checks"]
    if not targets or len(targets) != len(checks):
        return None
    scopes = {tuple(t["scope"]) for t in targets}
    if len(scopes) != 1 or not all(scopes):
        return None
    (scope,) = scopes
    if any(key is None or key == "" for key in scope):
        return None
    valid = usable_refs(ledger)
    ns = ledger.namespace

    def key(w):
        return canonical(w["tool"], w["arguments"], registry, ns)

    first = key(plan)
    prior = {canonical(e["tool"], e["args"], registry, ns) for e in ledger.entries}
    if not first or first in prior or plan["native"] not in valid:
        return None
    state = {(r["candidate"], tuple(r["scope"]), r["axis"]): r for r in ledger.gap_history.snapshot()}
    candidates = {}
    for c, info in ledger.evaluated:
        if (
            tuple(info.get("competition_scope_key") or ()) == scope
            and info.get("candidate_source") == "observed"
            and info.get("candidate") == c.identity
        ):
            if c.identity in candidates:
                return None
            candidates[c.identity] = info
    grouped = {}
    for target, wire in zip(targets, checks, strict=True):
        name = target["candidate"]
        info = candidates.get(name, {})
        binding = state.get((name, scope, "B"), {})
        mechanism = state.get((name, scope, "M"), {})
        if (
            target["axis"] != "B"
            or binding.get("status") != "actionable"
            or binding.get("verdict") != "unknown"
            or binding.get("refs")
            or wire not in binding.get("checks", ())
            or mechanism.get("status") not in ("open", "blocked", "actionable")
            or mechanism.get("verdict") != "unknown"
            or mechanism.get("refs")
            or mechanism.get("reason") in ("unverified_source", "incomplete_proof")
            or info.get("advisor_read_alternatives")
            or set(condition_targets(info) or ()) != {"B"}
            or wire not in info.get("next_checks", ())
        ):
            continue
        batch = info.get("advisor_read_batch") or ()
        if len(batch) != 2 or wire not in batch or not all(isinstance(w, dict) for w in batch):
            continue
        if any(
            type(w.get("basis")) is not int
            or w["basis"] not in valid
            or w["basis"] != wire["basis"]
            or select_check([w], ledger, registry)[0] != w
            for w in batch
        ):
            continue
        partner = batch[1] if batch[0] == wire else batch[0]
        second = key(partner)
        if key(wire) != first or not second or second == first or second in prior:
            continue
        grouped.setdefault((second, wire["basis"]), set()).add(name)
    if len(grouped) != 1:
        return None
    (((second, basis), names),) = grouped.items()
    return dict(
        action=first, companion=second, basis=basis, scope=scope, candidates=sorted(names), target="BM"
    )
