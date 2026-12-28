"""Common contract for already validated, capture-scoped discrimination proofs.

Domain constructors establish the actual causal predicate. This module does
not accept an arbitrary claimed proof, nor turn a local predicate into global X.
"""
from dataclasses import dataclass
from enum import Enum
from asrs_predicates import complete_partition


class EvidencePattern(str, Enum):
    CONFIGURATION = "configuration_relation"
    NUMERIC = "numeric_constraint"
    STATE = "functional_state"
    TEMPORAL = "temporal_relation"
    DEPENDENCY = "dependency_relation"
    COUNTERWITNESS = "positive_counterwitness"


DOMAIN_PATTERNS = {
    "bound_service_backend_declared_route_predicates": (
        EvidencePattern.CONFIGURATION, EvidencePattern.DEPENDENCY, EvidencePattern.COUNTERWITNESS),
    "captured_same_node_stopped_service_predicates": (
        EvidencePattern.STATE, EvidencePattern.DEPENDENCY, EvidencePattern.COUNTERWITNESS),
    "captured_runtime_operation_provider_state_predicates": (
        EvidencePattern.STATE, EvidencePattern.DEPENDENCY, EvidencePattern.COUNTERWITNESS),
    "captured_effective_selector_taint_cordon_predicates": (
        EvidencePattern.CONFIGURATION, EvidencePattern.COUNTERWITNESS),
    "captured_absolute_capacity_and_placement_predicates": (
        EvidencePattern.NUMERIC, EvidencePattern.CONFIGURATION, EvidencePattern.COUNTERWITNESS),
    "captured_liveness_peer_configuration_predicates": (
        EvidencePattern.CONFIGURATION, EvidencePattern.STATE, EvidencePattern.COUNTERWITNESS),
    "captured_quota_rejection_and_account_state": (
        EvidencePattern.NUMERIC, EvidencePattern.TEMPORAL, EvidencePattern.STATE, EvidencePattern.COUNTERWITNESS),
}


def receipt_set(values):
    if not isinstance(values, (list, tuple, set, frozenset)):
        return None
    # Native and automatic observation identifiers occupy different signed
    # integer spaces. The domain validator, not the sign, establishes provenance.
    if any(type(v) is not int or v == 0 for v in values):
        return None
    return frozenset(values)


@dataclass(frozen=True)
class DiscriminationObligation:
    rival: str
    predicate: str
    receipts: frozenset


@dataclass(frozen=True)
class LocalProof:
    domain: str
    scope_key: tuple
    patterns: tuple
    coverage: frozenset
    obligations: tuple
    outside_domain: frozenset
    limits: tuple
    global_exclusion: str

    @property
    def locally_sufficient(self):
        # Construction occurs ONLY after both the domain validator and
        # common receipt/scope/partition checks succeed.
        return bool(self.scope_key and self.coverage and self.obligations)


def normalize_validated_proof(candidate, info, certificate):
    """Validate common invariants of a domain-validator result.

    Callers must first run the domain-specific validator against the
    actual observation-derived facts. This structural check alone is not
    a causal validator. The known-rival partition is finite, not exhaustive.
    """
    if not isinstance(certificate,dict):
        return None
    domain = certificate.get("domain")
    scope = certificate.get("scope_key")
    if (not isinstance(domain,str) or domain not in DOMAIN_PATTERNS
            or not isinstance(scope,(tuple,list)) or not scope
            or list(scope) != info.get("competition_scope_key")
            or not all(isinstance(x,str) and x for x in scope)
            or not all(candidate.conditions[k]=="supported" for k in "BML")
            or candidate.conditions["X"] not in {"unknown","supported"}
            or certificate.get("global_exclusion") != candidate.conditions["X"].value
            or any(certificate.get(k)!="supported" for k in ("K_local","D_local","X_local"))):
        return None
    expected = set(info.get("known_rival_causes", ()))
    outside = certificate.get("outside_domain_causes", [])
    witnesses = certificate.get("rival_counterwitnesses")
    coverage = receipt_set(certificate.get("coverage_refs"))
    limits = certificate.get("limits")
    if (not isinstance(outside,(list,tuple)) or any(not isinstance(x,str) or not x for x in outside)
            or not isinstance(witnesses,dict) or not witnesses or not coverage
            or not isinstance(limits,(list,tuple)) or not limits
            or not all(isinstance(x,str) and x for x in limits)):
        return None
    outside = frozenset(outside)
    if not complete_partition(expected,witnesses,outside):
        return None
    obligations = []
    for rival, witness in sorted(witnesses.items()):
        if not isinstance(witness,dict):
            return None
        refs = receipt_set(witness.get("refs"))
        predicate = witness.get("predicate")
        if not isinstance(predicate,str) or not predicate or not refs or not refs <= coverage:
            return None
        obligations.append(DiscriminationObligation(rival,predicate,refs))
    return LocalProof(domain,tuple(scope),DOMAIN_PATTERNS[domain],coverage,
                      tuple(obligations),outside,tuple(limits),certificate["global_exclusion"])
