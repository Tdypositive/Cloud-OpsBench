"""Generic mechanism-oriented acquisition and provenance for the native CDEA loop.

Only already admitted, complete read groups can influence the priority.
Declared tests are NOT observed outcomes or proof of discrimination.
No candidate verdict, fault-specific rule, model call or stop control.
"""
from dataclasses import replace
import json


def mechanism_pool(checks, remaining):
    """Prefer complete local mechanism/linkage batches to generic coverage.

    Preserve the existing joint competition policy whenever a complete
    competition group is available. Preserve explicitly declared decision
    tests alongside mechanism/linkage tests. An incomplete AND batch never
    becomes a singleton. If no such batch is feasible, keep normal planning.
    """
    checks = list(checks)
    available = {c.signature for c in checks}
    groups = {g for c in checks for g in c.read_groups
              if g[1] and g[1] <= available and len(g[1]) <= remaining
              and all(g in member.read_groups for member in checks
                      if member.signature in g[1])}
    competition = {(g, goal) for c in checks for g, goal, _ in c.competition_groups
                   if (g, goal) in groups}
    if competition:
        return checks, "preserve_joint_competition_policy"
    material = {(g, goal) for c in checks for g, goal, kind in c.condition_groups
                if kind in {"M", "L"} and (g, goal) in groups}
    material |= {g for c in checks for g in c.decision_groups if g in groups}
    if not material:
        return checks, "ordinary_admitted_pool"
    # Keep complete goals, including every member, and remove group labels
    # not present in this subpool to avoid rewarding a different obligation.
    result = []
    for c in checks:
        local = {g for g in material if c.signature in g[1] and g in c.read_groups}
        if local:
            result.append(replace(c,
                read_groups=tuple(g for g in c.read_groups if g in local),
                decision_groups=tuple(g for g in c.decision_groups if g in local),
                condition_groups=tuple(x for x in c.condition_groups if x[:2] in local),
                competition_groups=tuple(x for x in c.competition_groups if x[:2] in local)))
    return result, "complete_declared_mechanism_or_linkage_tests"


def acquisition_basis(check):
    """Record intended test types and actual admitted source references."""
    return {"basis_refs": list(check.evidence_refs),
            "declared_tests": sorted({kind for _, _, kind in check.condition_groups}),
            "declared_competition_test": bool(check.competition_groups),
            "declared_decision_test": bool(check.decision_groups),
            "role": check.role}


def comparison_context(ledger, records):
    """Bounded pointer-only view; full raw observations remain available.

    Use recorded action provenance, not candidate labels or inferred causal
    claims. A failed return cannot appear as a successful test receipt.
    """
    observed = {e["step"]: e for e in ledger.entries
                if e.get("status") == "observed" and not e.get("error")}
    if not observed:
        return ""
    links = []
    seen = set()
    for record in reversed(records):
        read = record.get("read") or {}
        receipt = read.get("receipt") or {}
        basis = record.get("selected_basis") or {}
        ref = receipt.get("step")
        if (read.get("status") != "read" or ref not in observed or ref in seen
                or receipt != observed[ref] or not basis):
            continue
        refs = list(dict.fromkeys(basis.get("basis_refs", [])))
        if not refs or not all(r in observed and r != ref for r in refs):
            continue
        seen.add(ref)
        links.append({"receipt": ref, "basis_refs": refs[:4],
                      "additional_basis_refs": max(0, len(refs)-4),
                      "intended_tests": basis.get("declared_tests", []),
                      "competition_test_declared": basis.get("declared_competition_test", False)})
        if len(links) == 4:
            break
    return ("\n\n## CDEA mechanism-oriented evidence use\n"
            "Separate the observed abnormal effect from its possible generating mechanisms. "
            "Compare plausible explanations only where the recorded observations support the same incident scope. "
            "Ask which observed facts would differ between those explanations; a shared symptom or identity is not a discriminator. "
            "Check each proposed mechanism against the original observations and note contrary or unavailable evidence. "
            "A declared test or completed read does not establish its outcome; missing evidence is not refutation. "
            "Do not repeat an unchanged observation merely to inspect it. "
            "Use the original diagnostic protocol; this guidance makes no acceptance or stopping decision."
            + ("\nRecent acquired receipts and their read bases (not causal edges): "
               + json.dumps(links, ensure_ascii=False, separators=(",", ":")) if links else ""))
