"""Receipt-bound CDEA placement contrast and prerequisite continuation.

Only a bound Pending Pod / active workload and the captured node domain may
produce a view. A template is not an effective Pod rule. Neither event counts
nor a coverage partition establishes historical linkage, rival exclusion, a
preferred diagnosis, or when to Submit. This module adds no ASRS criterion.
"""
from dataclasses import dataclass
import json

from asrs_placement_sets import minimal_covers
from asrs_scheduling import (AFFINITY, CORDON, SELECTOR, TAINT, descriptions,
                             observed_rows, same_read)
from cdea_actions import select_check, validated_arguments
from observation_helpers import cluster_snapshot, field, named, resource_type
from placement_observations import deployment_affinity, match_requirement

SECTION = "\n\n## CDEA captured placement contrast\n"
DOMAIN = "captured_node_inventory_and_active_template_not_scheduling_attempt"


@dataclass(frozen=True)
class Prerequisite:
    """The exact already admissible wire and its independently bound proof prefix."""
    scope: tuple
    candidate: str
    tool: str
    wire: str
    basis: tuple
    predicate: str = "bind_active_workload_placement_template"
    # This adapter recognizes only the corresponding documented native
    # selection; a different skill may intentionally abandon this proof path.
    compatible_symptoms: frozenset = frozenset({"pending_or_unschedulable_pod"})

    @property
    def arguments(self):
        return json.loads(self.wire)

    @property
    def identity(self):
        return self.scope, self.tool, self.wire

    @property
    def source_refs(self):
        return [ref for ref, _ in self.basis]

    def descriptor(self):
        return dict(tool=self.tool, arguments=self.arguments, basis_refs=self.source_refs,
                    candidate=self.candidate, role="scoped_template_prerequisite",
                    predicate=self.predicate, authority="comparison_input_only")


def _observed(ledger):
    return {e["step"]:e for e in ledger.entries if e["status"]=="observed" and not e.get("error")}


def _scopes(ledger, evaluated):
    """Only the same scoped independent validator, never semantic proposals."""
    observed=_observed(ledger)
    for candidate,info in evaluated:
        cause,_,obj=candidate.identity.partition("@")
        scope=info.get("competition_scope_key")
        placement=info.get("placement_domain") or {}
        predicates=info.get("captured_placement_predicates") or {}
        refs=set(placement.get("refs",()))
        domain=set(placement.get("nodes",()))
        if (cause!=AFFINITY or not obj.startswith("app/") or candidate.scope!="snapshot"
                or info.get("candidate_source")!="observed" or info.get("validator")!="snapshot_scheduling"
                or not scope or not all(isinstance(s,str) and s for s in scope)
                or candidate.conditions["B"]!="supported"
                or any(candidate.conditions[k] in {"refuted","conflict"} for k in "BML")
                or not refs or not refs<=observed.keys() or not domain
                or domain!=set(predicates.get("nodes",()))
                or not set(predicates.get("refs",()))<=refs):
            continue
        blocks=predicates.get("blocked",{})
        if not all(k in blocks and set(blocks[k])<=domain for k in (CORDON,SELECTOR,TAINT)):
            continue
        yield (candidate,info,tuple(scope),obj[4:],placement,refs,domain,blocks)


def _template(ledger, info, app, observed, captured):
    """Only a single same-scope deployment joined to the observed active RS."""
    ns=ledger.namespace
    rows=observed_rows(ledger)
    dep,raw=same_read(descriptions(rows,ns,"deployments",app,ledger=ledger))
    yaml_ref,yaml=same_read([(e["step"],raw) for e,raw in rows
                            if e["tool"]=="GetAppYAML" and e["args"].get("app_name")==app])
    if (not raw or not yaml or dep not in observed or yaml_ref not in observed
            or not named(raw,ns,app)
            or field(raw,"NewReplicaSet").split()[:1]!=[info.get("replicaset")]):
        return None
    inventory=[ref for ref in captured if observed[ref]["tool"]=="GetClusterConfiguration"]
    if len(inventory)!=1:
        return None
    cluster=cluster_snapshot(ledger.raw(inventory[0]))
    if not cluster:
        return None
    terms=deployment_affinity(yaml,ns,app)
    if not isinstance(terms,list) or not terms:
        # Missing or empty terms do not demonstrate the effective Pod is clear.
        return None
    clauses=[term.get("matchExpressions") for term in terms if isinstance(term,dict) and not term.get("matchFields")]
    if len(clauses)!=len(terms) or not all(isinstance(clause,list) and clause for clause in clauses):
        return None
    try:
        blocked={node["name"] for node in cluster["nodes"]
                 if not any(all(match_requirement(node["labels"],expr) for expr in clause)
                            for clause in clauses)}
    except (KeyError,TypeError,ValueError,AttributeError):
        return None
    return blocked,{dep,yaml_ref}|captured


def prerequisites(ledger,evaluated,registry):
    """One typed missing input; no candidate-count preference or guesswork.

    An already observed YAML plus a useful partial placement contrast is
    required before automatically asking to bind that template. Incompleteness
    is not a refutation and is never permission to sweep a namespace.
    """
    observed=_observed(ledger)
    # An independent cross-receipt conflict is not a reason to auto-chain.
    if getattr(ledger,"state",{}).get("conflicts"):
        return []
    result={}
    for cand,info,key,app,_,refs,domain,blocks in _scopes(ledger,evaluated):
        if (cand.conditions["M"]!="unknown" or not info.get("event_counts",{}).get(SELECTOR)
                or not any(0<len(set(blocks[k]))<len(domain) for k in (CORDON,SELECTOR,TAINT))):
            continue
        yaml_ref,yaml=same_read([(e["step"],raw) for e,raw in observed_rows(ledger)
                                if e["tool"]=="GetAppYAML" and e["args"].get("app_name")==app])
        # Don't buy binding reads for an absent/malformed template input.
        terms=deployment_affinity(yaml,ledger.namespace,app) if yaml else None
        if yaml_ref not in observed or not isinstance(terms,list) or not terms:
            continue
        offers=info.get("next_checks",())
        if len(offers)!=1:
            continue
        o,=offers
        args=o.get("arguments") or {}
        if (o.get("tool")!="DescribeResource" or resource_type(args)!="deployments"
                or args.get("name")!=app or o.get("basis") not in refs):
            continue
        _,admitted=select_check([o],ledger,registry)
        if len(admitted)!=1:
            continue
        canonical=validated_arguments(o["tool"],args,registry,ledger.namespace)
        if canonical is None:
            continue
        full_refs=refs|{yaml_ref}
        p=Prerequisite(key,cand.identity,o["tool"],json.dumps(canonical,sort_keys=True,separators=(",",":")),
                       tuple(sorted((ref,observed[ref]["observation_sha256"]) for ref in full_refs)))
        result[p.identity]=p
    return list(result.values())


def trigger_comparison(displayed, domain, joint_covers):
    """Separate same-snapshot coverage from relative incident-trigger support.

    This adapter has no receipt validator for change history or the effective
    rule/state at the failed Pod attempt. Do not promote a candidate using
    read order, event age, or the observed number of blocked nodes.
    """
    full = sorted(h for h, nodes in displayed.items() if nodes == domain)
    participants = sorted(displayed)
    covered = set().union(*displayed.values())
    if not domain <= covered:
        fit = "captured_domain_partially_explained"
    elif full:
        fit = "single_predicate_can_cover_snapshot"
    elif joint_covers:
        fit = "only_joint_predicates_cover_snapshot"
    else:
        fit = "coverage_indeterminate"
    unresolved = len(participants) > 1
    return dict(snapshot_fit=fit,
                trigger_comparison="unresolved_between_displayed_mechanisms" if unresolved
                                   else "trigger_not_established",
                unresolved_candidates=participants if unresolved else [],
                candidates_ranked_by_incident_evidence=[],
                singleton_snapshot_covers=full,
                needed_discriminator="same_incident_effective_state_or_validated_before_after_change",
                evidence_limit="no_validated_acquisition_path_in_current_placement_adapter")


def comparisons(ledger,evaluated):
    observed=_observed(ledger)
    views=[]
    for candidate,info,key,app,placement,refs,domain,blocks in _scopes(ledger,evaluated):
        seen={
            "cordon":set(blocks[CORDON]),
            "effective_pod_selector":set(blocks[SELECTOR]),
            "ordinary_taint":set(blocks[TAINT]),
        }
        witness={name:sorted(refs) for name in seen}
        active=_template(ledger,info,app,observed,refs)
        if active is not None and not active[0]<=domain:
            active=None
        if active is not None:
            seen["active_template_required_affinity"],w=active
            witness["active_template_required_affinity"]=sorted(w)
        union=set().union(*seen.values())
        singleton=[name for name,value in seen.items() if value==domain]
        # A smaller blocker set can coexist with, but does not necessarily
        # contribute to, a different independently full observed predicate.
        exclusive={name:len(value-set().union(*(v for k,v in seen.items() if k!=name)))
                   for name,value in seen.items()}
        view=dict(target="app/"+app,scope=DOMAIN,
                  captured_nodes=len(domain),non_cordoned_nodes=len(set(placement["remaining_nodes"])),
                  conditions={name:dict(blocked_nodes=len(value),exclusive_to_this_observed_predicate=exclusive[name],
                                        refs=witness[name]) for name,value in seen.items()},
                  active_template_state="bound_template_rule_only" if active is not None else "unknown_or_unbound",
                  covered_by_displayed_predicates=len(union),
                  not_blocked_by_displayed_predicates=len(domain-union),
                  singleton_covers_capture=singleton,
                  joint_cover_without_singleton=union==domain and not singleton,
                  matches_active_template_and_cordoned=(len(seen["cordon"]-seen["active_template_required_affinity"])
                      if "active_template_required_affinity" in seen else None),
                  joint_is_not_independent_cause=True,effective_pod_affinity_verified=False,
                  same_attempt_linkage_verified=False,global_exclusion_verified=False)
        # Displayed predicates can jointly cover this snapshot even though
        # no one predicate is sufficient. Minimal covers use set membership,
        # not numbers of failures or the scheduler's relative event counts.
        identities = {"cordon": CORDON, "effective_pod_selector": SELECTOR,
                      "ordinary_taint": TAINT, "active_template_required_affinity": AFFINITY}
        displayed = {identities[k]+"@app/"+app: nodes for k, nodes in seen.items() if nodes}
        covers = [cover for cover in minimal_covers(domain, displayed) if len(cover) > 1]
        view["candidate_scope"] = list(key)
        view["incident_trigger_comparison"] = trigger_comparison(displayed, domain, covers)
        view["displayed_relations"] = dict(
            coexisting_predicates=sorted(displayed) if len(displayed) >= 2 else [],
            joint_covers=covers,
            basis_refs=sorted(set().union(*(witness[k] for k in seen if seen[k]))),
            same_attempt="unknown", initiating_change="unknown",
            removal_effect="displayed_predicates_only_not_observed_recovery")
        view["temporal_observability"] = dict(
            capability="no_validated_acquisition_path",
            unknown=["pre_incident_state","triggering_change","attempt_time_node_state",
                     "effective_pod_affinity","observed_recovery"],
            basis_refs=sorted(set().union(*witness.values())))
        views.append(view)
    return views


def render(ledger,evaluated,pending=None):
    views=comparisons(ledger,evaluated)
    if not views:
        return ""
    bounded=sorted(views,key=lambda x:x["target"])[:4]
    packet=dict(comparisons=bounded,omitted=len(views)-len(bounded),
                scoped_pending_input=pending.descriptor() if pending else None)
    return (SECTION+json.dumps(packet,ensure_ascii=False,separators=(",",":"))+
            "\nCounts apply to the captured nodes and displayed predicates only. Separate "
            "cordon, effective Pod node selector, ordinary taint, and required affinity of the "
            "bound Deployment template. A node not blocked by the displayed predicates is not "
            "verified schedulable. Joint coverage does not make any one blocker sufficient; a "
            "template mismatch is not an observed effective Pod rule or same-attempt symptom "
            "linkage. No validated history is available to this planner for these unknowns; "
             "the observation order, event age and displayed predicate removal do not establish a trigger or recovery. "
             "If trigger comparison is unresolved, keep the mechanisms distinct from their shared effect; "
             "do not infer precedence from snapshot coverage or from the last remaining node. "
             "A pending input is optional investigation context, not a cause ranking or "
            "an instruction to accept or submit.")
