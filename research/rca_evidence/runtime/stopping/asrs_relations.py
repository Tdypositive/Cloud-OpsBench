"""Pairwise observed relation and conservative stop obligation.

Relation is about the captured effect, not global incident causality.
An unknown relation can carry a blocking obligation. Refutation of a
local predicate is not proof of independence. No rule establishes
independence merely from different scopes or absent topology edges.
"""
from dataclasses import dataclass
from enum import Enum


class Relation(str, Enum):
    COMPETING = "competing"
    CONTRIBUTING = "contributing"
    HISTORICAL = "historical"
    INDEPENDENT = "independent"
    UNKNOWN = "unknown"


class Obligation(str, Enum):
    BLOCKING = "blocking"
    UNRESOLVED = "unresolved"
    CERTIFICATE_REQUIRED = "certificate_required"
    LOCAL_REFUTATION = "local_refutation"
    NOT_ASSESSED = "not_assessed"


@dataclass(frozen=True)
class RelationAssessment:
    candidate: str
    relation: Relation
    obligation: Obligation
    same_effect_scope: bool
    reason: str
    witness: dict | None = None

    def report(self):
        return {"candidate":self.candidate,"relation_state":self.relation.value,
                "stop_obligation":self.obligation.value,"same_effect_scope":self.same_effect_scope,
                "relation_reason":self.reason,"relation_witness":self.witness}


def placement_relation(lead, lead_info, rival, rival_info):
    """Distinguish a verified complementary cordon from a standalone rival.

    Both candidates must describe the exact same captured Pod and node
    domain. A partial cordon does not cover the remaining nodes; the lead
    must independently cover every one of those remaining nodes. This is
    a conditional placement explanation, not refutation of cordon.
    """
    if (lead_info.get("validator") != "snapshot_scheduling"
            or rival_info.get("validator") != "snapshot_scheduling"
            or not lead_info.get("competition_scope_key")
            or lead_info["competition_scope_key"] != rival_info.get("competition_scope_key")
            or rival.identity.split("@", 1)[0] != "node_cordon_mismatch"
            or rival.conditions["L"] != "unknown"
            or not all(lead.conditions[k] == "supported" for k in "BML")
            or not all(rival.conditions[k] == "supported" for k in "BM")):
        return None
    domain = lead_info.get("placement_domain")
    if not domain or domain != rival_info.get("placement_domain"):
        return None
    nodes, cordon, remaining = (set(domain[k]) for k in ("nodes", "cordoned_nodes", "remaining_nodes"))
    refs = set(domain.get("refs", ()))
    cause = lead.identity.split("@", 1)[0]
    if (not refs or not refs <= lead.linkage.positive or not refs <= rival.mechanism.positive
            or not cordon or not remaining or cordon & remaining or cordon | remaining != nodes
            or set(lead_info.get("blocked_nodes", {}).get(cause, ())) != remaining
            or set(rival_info.get("blocked_nodes", {}).get("node_cordon_mismatch", ())) != cordon):
        return None
    return {"candidate": rival.identity, "relation": "complementary_partial_placement_constraint",
            "blocked_nodes": sorted(cordon), "unblocked_by_this_constraint": sorted(remaining),
            "refs": sorted(refs), "limit": "conditional_on_captured_cordon_not_global_refutation"}


def historical_creation_pattern(lead, info, rival, details):
    """Recognize a strictly ordered, same-source historical competitor.

    This pattern alone does not establish recovery. It can identify
    whether a future positive account read could change the adjudication.
    """
    if (info.get("validator") != "snapshot_quota" or details.get("validator") != "snapshot_account"
            or not info.get("competition_scope_key")
            or info["competition_scope_key"] != details.get("competition_scope_key")
            or not all(lead.conditions[k] == "supported" for k in "BML")
            or not all(rival.conditions[k] == "supported" for k in "BM")
            or rival.conditions["L"] != "unknown"):
        return None
    events = info.get("recorded_rejections", [])
    if not events or events != details.get("recorded_rejections"):
        return None
    name = lead.identity.split("@",1)[0]
    other = rival.identity.split("@",1)[0]
    if other != "missing_service_account":
        return None
    recent = [e for e in events if not e.get("definitely_older_than_an_observed_rejection")]
    older = [e for e in events if other in e.get("mechanisms", [])]
    sources = {e.get("source") for e in events}
    if (not recent or not older or len(sources) != 1
            or not sources <= lead.linkage.positive or not sources <= rival.mechanism.positive
            or any(e.get("mechanisms") != [name] for e in recent)
            or any(not e.get("definitely_older_than_an_observed_rejection") for e in older)):
        return None
    # Explicit pairwise non-overlap, not merely list order.
    for previous in older:
        for current in recent:
            a, b = previous.get("last_displayed_age_seconds"), current.get("last_displayed_age_seconds")
            if not a or not b or a[0] <= b[1]:
                return None
    return {"candidate":rival.identity,
            "older_age_intervals":[e["last_displayed_age_seconds"] for e in older],
            "recent_age_intervals":[e["last_displayed_age_seconds"] for e in recent],
            "refs":sorted(sources)}


def historical_creation_relation(lead, info, rival, details):
    """Require observed current account existence in addition to age order."""
    pattern = historical_creation_pattern(lead, info, rival, details)
    present = set(details.get("current_context", {}).get("configured_account_present_refs", []))
    if not pattern or not present:
        return None
    return dict(pattern, relation="older_observed_rejection_current_account_present",
                refs=sorted(set(pattern["refs"]) | present),
                limit="historical_mechanism_retained_not_attempt_refutation")


def assess_relation(lead, info, rival, details):
    """Classify pairwise relationship using only validated findings.

    Cross-scope positive B/M or B/L is still a blocking UNKNOWN, not a
    claim that the two mechanisms explain the same effect. Historical and
    contributor relations require their existing independent witnesses;
    neither alone waives the need for a valid matching certificate.
    """
    scope = info.get("competition_scope_key")
    same = bool(scope and details.get("competition_scope_key")==scope)
    local = [rival.conditions[k] for k in "BML"]
    def result(relation, obligation, reason, witness=None):
        return RelationAssessment(rival.identity,relation,obligation,same,reason,witness)
    if "conflict" in rival.conditions.values():
        return result(Relation.UNKNOWN,Obligation.BLOCKING,"conflicting_evidence")
    if "refuted" in local:
        return result(Relation.UNKNOWN,Obligation.LOCAL_REFUTATION,"local_predicate_refuted")
    if local[0]=="supported" and ("supported" in local[1:]):
        witness = placement_relation(lead,info,rival,details)
        if witness:
            return result(Relation.CONTRIBUTING,Obligation.CERTIFICATE_REQUIRED,
                          "verified_partial_placement_relation",witness)
        witness = historical_creation_relation(lead,info,rival,details)
        if witness:
            return result(Relation.HISTORICAL,Obligation.CERTIFICATE_REQUIRED,
                          "verified_older_rejection_current_account",witness)
        return result(Relation.COMPETING if same else Relation.UNKNOWN,Obligation.BLOCKING,
                      "bound_positive_same_effect" if same else "positive_cross_scope_unresolved")
    if same or details.get("candidate_source")=="draft":
        return result(Relation.UNKNOWN,Obligation.UNRESOLVED,"incomplete_local_evidence")
    return result(Relation.UNKNOWN,Obligation.NOT_ASSESSED,"no_verified_relevance_relation")


def assess_relations(evaluated, lead, info):
    return [assess_relation(lead,info,rival,details)
            for rival,details in evaluated
            if rival.scope==lead.scope and rival.identity!=lead.identity]
