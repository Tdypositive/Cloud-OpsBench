"""Observation-conditioned Advisor batches; enabled only for development runs.

No future tool arguments are invented. A successful read may expose new
identities; the next round rebuilds the pool from the actual observations.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace

from cdea_actions import CandidateReadCapability, Check, select_check, validated_arguments
from cdea_query_identity import contract_of,query_allowed


_context = ContextVar("snapshot_advisor_context", default=None)


@contextmanager
def validator_advice(component, rules, *, observable=False):
    token = _context.set((component, rules, observable))
    try:
        yield
    finally:
        _context.reset(token)


def current_choices(state, registry, remaining, *, history=None, discovery=None):
    context = _context.get()
    if context is None:
        return None
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot_candidates

    ledger = EvidenceLedger(state.metadata["namespace"])
    for step in state.history if history is None else history:
        if (step.action_type == "tool" and isinstance(step.action_input, dict)
                and isinstance(step.observation or "", str)):
            ledger.append(step)
    component, rules, observable = context
    evaluated = (evaluate_snapshot_candidates(ledger, [], component, rules, observable=True)
                 if observable else evaluate_snapshot_candidates(ledger, [], component, rules))
    planned = candidate_choices(evaluated, ledger, registry, remaining)
    if planned is not None and discovery is not None:
        planned = merge_discovery(planned, discovery(), ledger, registry)
    return planned


def semantic_key(ledger,registry,check):
    contract=contract_of(ledger,registry)
    return contract.active_query(check.tool,check.arguments) if contract is not None else None


def semantic_pool_contains(ledger,registry,pool,check):
    identity=semantic_key(ledger,registry,check)
    return identity is not None and any(semantic_key(ledger,registry,c)==identity for c in pool.values())


def merge_discovery(planned, discovery, ledger, registry):
    """Keep independent inventory discovery in the shared typed action pool.

    A discovery action must pass the same scoped anchor/schema/prior-read
    gate. A discovery alias of a required batch member cannot manufacture
    a singleton shortcut to completing that batch.
    """
    question, checks, refs = planned
    _, offered, bases = discovery
    pool = {c.signature: c for c in checks}
    added = []
    for item in offered:
        anchors = set()
        for basis in bases:
            offer = {"tool": item.tool, "arguments": item.arguments, "basis": basis,
                     "supports": "The scoped resource observation corroborates an observed workload symptom.",
                     "challenges": "The scoped resource observation does not corroborate that workload symptom."}
            _, allowed = select_check([offer], ledger, registry)
            if allowed:
                anchors.add(basis)
        if not anchors:
            continue
        args = validated_arguments(item.tool, item.arguments, registry, ledger.namespace)
        if args is None:
            continue
        check = Check("inventory_discovery", item.tool, args)
        if check.signature in pool or semantic_pool_contains(ledger,registry,pool,check):
            continue
        singleton = frozenset({check.signature})
        pool[check.signature] = replace(check, read_groups=((singleton, singleton),),
                                        evidence_refs=tuple(sorted(anchors)))
        added.extend(anchors)
    if not added:
        return planned
    return (question + " Independent observed resource discovery remains available in the same pool.",
            [pool[key] for key in sorted(pool)], sorted(set(refs) | set(added)))


def component_certificate_check(candidate, info, ledger, registry, remaining):
    """Reuse the finite-domain component planner's independently admitted wire.

    The peer service name is from its fixed mechanism catalogue, not a
    free-form offer. The original planner validates the exact stopped-state
    anchor, local effect and missing peer. Do not relax select_check for
    arbitrary names. Reject prior attempts, including unavailable returns.
    """
    if info.get("validator")!="snapshot_component":
        return None
    from asrs_component_effect import component_certificate_read_plan
    from observation_helpers import action_key
    prior=set()
    for entry in ledger.entries:
        args=validated_arguments(entry["tool"],entry["args"],registry,ledger.namespace)
        if args is not None:
            prior.add(action_key(entry["tool"],args))
    plan,wire=component_certificate_read_plan(ledger,candidate,info,registry,set(),remaining,"cdea")
    if wire is None or not plan or plan.get("selected") is None:
        return None
    args=validated_arguments(wire["tool"],wire["arguments"],registry,ledger.namespace)
    if args is None or action_key(wire["tool"],args) in prior:
        return None
    return Check("validator_read",wire["tool"],args),set(candidate.binding.positive)


def admit_read_batch(offers, ledger, registry, *, representatives=None):
    """Validate each wire independently; never borrow an invalid anchor.

    A proven-equivalent query may use a single real admitted wire; an AND
    group with multiple spellings is not automatically a complete group.
    The caller commits representatives only for an accepted batch.
    """
    current,rejected={},False
    local={}
    wires={}
    for offer in offers:
        _, allowed = select_check([offer], ledger, registry)
        if not allowed:
            rejected = True
            continue
        wire = allowed[0]
        args = validated_arguments(wire["tool"], wire["arguments"], registry, ledger.namespace)
        if args is None:
            rejected = True
            continue
        check=Check("validator_read",wire["tool"],args)
        q=semantic_key(ledger,registry,check)
        if q is not None:
            # Different merely equivalent raw aliases cannot discharge two
            # independently required sources. Keep one eligible wire, mark
            # an AND group containing both as not fully admitted.
            original=(wire["tool"],wire["arguments"])
            if q in wires and wires[q]!=original:
                rejected=True
            wires.setdefault(q,original)
            check=local.setdefault(q,(representatives or {}).get(q,check))
        current.setdefault(check.signature,(check,set()))[1].add(wire["basis"])
    return current, rejected


def declared_capabilities(offers, current, ledger, registry):
    """Collect only explicit annotations on the exact admitted validator wire."""
    import re
    declarations = {}
    for offer in offers:
        metadata = offer.get("cdea_read_capability") if isinstance(offer, dict) else None
        if not isinstance(metadata, dict) or set(metadata) != {"kind", "axes", "predicate"}:
            continue
        kind, axes, predicate = (metadata[k] for k in ("kind", "axes", "predicate"))
        if (kind not in ("prerequisite_context", "direct_discriminator")
                or not isinstance(axes, (list, tuple)) or not axes
                or any(axis not in ("M", "L") for axis in axes)
                or not isinstance(predicate, str) or not re.fullmatch(r"[a-z][a-z0-9_]{1,79}", predicate)):
            continue
        _, allowed = select_check([offer], ledger, registry)
        if len(allowed) != 1:
            continue
        wire, = allowed
        args = validated_arguments(wire["tool"], wire["arguments"], registry, ledger.namespace)
        if args is None:
            continue
        candidate=Check("validator_read",wire["tool"],args)
        key=candidate.signature
        q=semantic_key(ledger,registry,candidate)
        if q is not None:
            matches=[s for s,(c,_) in current.items() if semantic_key(ledger,registry,c)==q]
            if len(matches)!=1:
                continue
            key=matches[0]
        basis=wire["basis"]
        if key in current and basis in current[key][1] and type(basis) is int and basis != 0:
            cell = declarations.setdefault(key, {})
            for axis in axes:
                cell.setdefault(axis, {}).setdefault((kind, predicate), set()).add(basis)
    return declarations


def candidate_choices(evaluated, ledger, registry, remaining, *, defer_aggregate_only_discovery=False):
    """Convert independently admitted current validator batches to advice.

    An alternative is a singleton goal; a joint batch is not partially
    admitted. Identical obligations collapse regardless of candidate count.
    """
    from asrs_relations import assess_relation, Obligation, historical_creation_pattern
    pool, groups, refs, decision_groups, condition_groups, competition_groups = {}, {}, {}, {}, {}, {}
    candidate_groups, candidate_read_capabilities = {}, {}
    representatives={}
    def remember(current):
        for check,_ in current.values():
            q=semantic_key(ledger,registry,check)
            if q is not None:
                representatives.setdefault(q,check)
    # Before submission there is no proposed lead. A fully locally
    # supported anchor may have X refuted by another live explanation;
    # that does not invalidate its own local evidence.
    anchors=[(c,d) for c,d in evaluated if c.scope=="snapshot"
             and d.get("competition_scope_key") and all(c.conditions[k]=="supported" for k in "BML")
             and c.conditions["X"]!="conflict"]
    for candidate, info in evaluated:
        if (candidate.scope != "snapshot"
                or any(candidate.conditions[k] in {"refuted","conflict"} for k in "BML")
                or candidate.conditions["X"]=="conflict"):
            continue
        pairs=set()
        if info.get("competition_scope_key"):
            for anchor,detail in anchors:
                if anchor.identity==candidate.identity or detail.get("competition_scope_key")!=info["competition_scope_key"]:
                    continue
                relation=assess_relation(anchor,detail,candidate,info)
                if relation.obligation==Obligation.BLOCKING and relation.reason!="conflicting_evidence":
                    pairs.add((anchor.identity,candidate.identity))
        local_complete=all(candidate.conditions[k]=="supported" for k in "BML")
        certificate_offers=info.get("graded_creation_certificate_next_checks", ()) if local_complete and candidate.conditions["X"]=="unknown" else ()
        component_check=(component_certificate_check(candidate,info,ledger,registry,remaining)
                         if local_complete and candidate.conditions["X"]=="unknown" else None)
        if local_complete and not certificate_offers and component_check is None:
            continue
        # A rival's own exclusion can be refuted without refuting its
        # mechanism. Only an independently bound material pair warrants
        # the extra read opportunity; do not broaden all refuted X rows.
        if candidate.conditions["X"]=="refuted" and not pairs:
            continue
        batch = info.get("advisor_read_batch")
        together = bool(batch or info.get("all_next_checks_required"))
        offers=batch or info.get("next_checks", [])
        declared=info.get("next_check_obligations", ())
        identity_discovery=False
        if ("advisor_read_alternatives" not in info and not offers
                and info.get("graded_binding_next_checks") and candidate.conditions["B"]=="unknown"):
            offers=info["graded_binding_next_checks"]
            together=False
            declared=info.get("graded_binding_obligations", ())
            identity_discovery=True
        certificate_test=bool(certificate_offers) or component_check is not None
        if component_check is not None:
            offers=()
            together=True
            declared=()
            identity_discovery=False
            pairs=set()
        elif certificate_test:
            # Reuse the existing domain-validated certificate offers,
            # not arbitrary context. Keep conjunctive requirements intact.
            offers=certificate_offers
            together=True
            declared=()
            identity_discovery=False
            pairs=set()
            # A current-account read tests whether an explicitly older
            # rejection is historical. Quota inventory tests are local
            # certificate obligations, not tests of that temporal pair.
            from observation_helpers import resource_type
            if all(o.get("tool")=="DescribeResource"
                   and resource_type(o.get("arguments",{})) in {"serviceaccount","serviceaccounts","sa"}
                   and o["arguments"].get("name")==info.get("configured_account")
                   for o in offers):
                for rival,detail in evaluated:
                    if rival.identity!=candidate.identity and historical_creation_pattern(candidate,info,rival,detail):
                        relation=assess_relation(candidate,info,rival,detail)
                        if relation.obligation==Obligation.BLOCKING and relation.reason!="conflicting_evidence":
                            pairs.add((candidate.identity,rival.identity))
        targets={k for k in declared if k in "BML" and candidate.conditions.get(k)=="unknown"}
        if defer_aggregate_only_discovery and targets=={"B"} and not pairs and not certificate_test:
            from cdea_workload_discovery import defer_performance_identity
            if defer_performance_identity(candidate,info):
                continue
        # An explicitly declared OR of complete AND batches is not a flat
        # list of checks. Only current validator output may declare it.
        # Every alternative tests the SAME declared local obligation(s).
        if "advisor_read_alternatives" in info and not certificate_test:
            alternatives = info["advisor_read_alternatives"]
            if (local_complete or not targets or not isinstance(alternatives, (list, tuple))
                    or not alternatives):
                continue
            identity_discovery = False
            admitted = []
            for alternative in alternatives:
                if not isinstance(alternative, (list, tuple)) or not alternative:
                    continue
                current,rejected=admit_read_batch(alternative,ledger,registry,representatives=representatives)
                if current and not rejected:
                    remember(current)
                    admitted.append((current,alternative))
            # A common non-action group label ensures equivalent paths do
            # not earn multiple decision/condition rewards in CDEA.
            # Only the second member of read_groups is a completion goal.
            # Performance app identity is now mechanism-independent.
            # CPU and network hypotheses must not multiply the value of
            # the SAME scoped B observation. Never merge M/L obligations.
            identity=candidate.identity
            if (targets=={"B"} and info.get("validator")=="snapshot_performance_context"
                    and identity.partition("@")[0] in {"pod_cpu_overload","pod_network_delay"}
                    and identity.partition("@")[2].startswith("app/")):
                identity="application_identity:"+str(ledger.namespace)+":"+identity.partition("@")[2]
            label = frozenset({"alternative-obligation:" + identity
                               + ":" + "".join(sorted(targets))})
            batches = [(current, label, (frozenset(current),), raw) for current, raw in admitted]
        else:
            current,rejected=admit_read_batch(offers,ledger,registry,representatives=representatives)
            if component_check is not None:
                check, basis = component_check
                current[check.signature] = (check, basis)
            if not current or (together and rejected):
                continue
            remember(current)
            batch = frozenset(current)
            goals = (batch,) if together else tuple(frozenset({key}) for key in sorted(batch))
            batches = [(current, batch, goals, offers)]
        for current, batch, goals, raw_offers in batches:
            scope = info.get("competition_scope_key")
            validator = info.get("validator")
            if (not certificate_test and not identity_discovery and targets & {"M", "L"}
                    and isinstance(scope, (list, tuple)) and scope
                    and all(isinstance(part, str) and part for part in scope)
                    and isinstance(validator, str) and validator):
                declared_wires = declared_capabilities(raw_offers, current, ledger, registry)
                for goal in goals:
                    for axis in targets & {"M", "L"}:
                        members = [declared_wires.get(s, {}).get(axis, {}) for s in goal]
                        if not members or any(len(m) != 1 for m in members):
                            continue
                        common = set.intersection(*(set(m) for m in members))
                        if len(common) != 1:
                            continue
                        kind, predicate = common.pop()
                        provenance = tuple(sorted(set().union(*(m[(kind, predicate)] for m in members))))
                        capability = CandidateReadCapability(batch, goal, candidate.identity, axis,
                            tuple(scope), kind, predicate, validator, provenance)
                        for key in goal:
                            candidate_read_capabilities.setdefault(key, set()).add(capability)
            for key, (check, basis) in current.items():
                pool[key] = check
                admitted_groups = {(batch, goal) for goal in goals if key in goal}
                groups.setdefault(key, set()).update(admitted_groups)
                if certificate_test or (not identity_discovery and info.get("read_goal_kind") == "local_link_test"):
                    decision_groups.setdefault(key, set()).update(admitted_groups)
                condition_groups.setdefault(key,set()).update((g,goal,k) for g,goal in admitted_groups for k in targets)
                identity_for_audit=getattr(candidate,"identity",None)
                if isinstance(identity_for_audit,str) and identity_for_audit:
                    candidate_groups.setdefault(key,set()).update((g,goal,identity_for_audit,k) for g,goal in admitted_groups for k in targets)
                if (targets or certificate_test) and not identity_discovery:
                    competition_groups.setdefault(key,set()).update((g,goal,p) for g,goal in admitted_groups for p in pairs)
                refs.setdefault(key, set()).update(basis)
    # Discovery is a separate opportunity, never a shortcut to completing
    # an existing joint batch or a claim of verified B/M/L evidence.
    from cdea_component_discovery import component_discovery
    from cdea_workload_discovery import workload_discovery, aggregate_only_discovery_targets
    workload_checks=(workload_discovery(ledger,registry,remaining,
        deferred_performance_targets=aggregate_only_discovery_targets(evaluated))
        if defer_aggregate_only_discovery else workload_discovery(ledger,registry,remaining))
    for check,basis in (component_discovery(ledger,registry,remaining)+workload_checks):
        key=check.signature
        if key in pool or semantic_pool_contains(ledger,registry,pool,check):
            continue
        pool[key]=check
        singleton=frozenset({key})
        groups[key]={(singleton,singleton)}
        refs[key]=basis
    if not pool:
        return None
    checks = [replace(pool[key], read_groups=tuple(sorted(groups[key], key=lambda g: (sorted(g[0]), sorted(g[1])))),
                      evidence_refs=tuple(sorted(refs[key])),
                      decision_groups=tuple(sorted(decision_groups.get(key, ()),
                                                   key=lambda g: (sorted(g[0]), sorted(g[1])))),
                      condition_groups=tuple(sorted(condition_groups.get(key, ()),
                                                   key=lambda g: (sorted(g[0]), sorted(g[1]), g[2]))),
                      candidate_groups=tuple(sorted(candidate_groups.get(key, ()),
                                                   key=lambda g: (sorted(g[0]), sorted(g[1]), g[2], g[3]))),
                      candidate_read_capabilities=tuple(sorted(candidate_read_capabilities.get(key, ()),
                          key=lambda c: (sorted(c.label), sorted(c.goal), c.candidate,
                                         c.condition, c.scope, c.kind, c.predicate, c.validator, c.basis_refs))),
                      competition_groups=tuple(sorted(competition_groups.get(key, ()),
                                                   key=lambda g: (sorted(g[0]), sorted(g[1]), g[2]))))
              for key in sorted(pool)]
    return ("Read current observation-bound candidate evidence gaps; re-evaluate after the returned observation.",
            checks, sorted(set().union(*refs.values())))
