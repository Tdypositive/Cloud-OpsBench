"""Evidence-based exclusion, restricted to a single admitted diagnostic scope."""
from asrs_decision import Finding, Verdict

# Initial rules from evidence_rules.json, NOT a validated exhaustive universe.
POD_RIVALS = ("namespace_cpu_quota_exceeded", "namespace_memory_quota_exceeded",
              "missing_service_account")


def exclusion(expected, observations, *, coverage_refs=frozenset()):
    """Aggregate independent rival findings; absence is not negative evidence.

    expected and observations use rival identities in one diagnostic scope.
    coverage_refs must be supplied by a trusted scope-coverage validator, never
    by the model or by the existence of a static rule list. Both polarities
    are retained when a complete exclusion proof conflicts with a rival proof.
    """
    expected = frozenset(expected)
    if not observations.keys() <= expected:
        raise ValueError("Unexpected rival identity")
    rows = [observations.get(key, Finding()) for key in expected]
    positive = frozenset()
    if coverage_refs and all(row.negative and not row.source_conflicts for row in rows):
        positive = frozenset(coverage_refs).union(*(row.negative for row in rows))
    negative = frozenset().union(*(row.positive for row in rows))
    conflicts = frozenset().union(*(row.source_conflicts for row in rows))
    return Finding(positive, negative, conflicts)


def rival_mechanism(dimension):
    if dimension in {"cpu", "requests.cpu", "limits.cpu"}:
        return POD_RIVALS[0]
    if dimension in {"memory", "requests.memory", "limits.memory"}:
        return POD_RIVALS[1]
    return "quota_dimension:" + dimension


def quota_exclusion(binding, linkage, exceeded_dimensions, mechanism_refs):
    """Evaluate only rivals evidenced at the same blocking admission attempt.

    The existing quota validator supplies numeric exceedances and admitted
    evidence refs. An additional exceeded dimension can explain the same
    rejection; it blocks a unique single-mechanism attribution, not the local
    fact that pods also exceed quota. Unmapped dimensions remain unresolved. No negative rival findings are inferred
    from omitted dimensions or from the rejection message alone.
    """
    expected = set(POD_RIVALS)
    observed = {}
    for dimension in exceeded_dimensions:
        rival = rival_mechanism(dimension)
        expected.add(rival)
        if (rival in POD_RIVALS[:2] and binding.verdict == Verdict.SUPPORTED
                and linkage.verdict == Verdict.SUPPORTED and mechanism_refs):
            observed[rival] = Finding(binding.positive | linkage.positive | mechanism_refs)
    finding = exclusion(expected, observed)
    return finding, {key: observed.get(key, Finding()) for key in sorted(expected)}
