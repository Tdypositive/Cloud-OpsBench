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
              if g[1] and g[1] <= available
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
                **({"candidate_groups":tuple(x for x in c.candidate_groups if x[:2] in local)}
                   if hasattr(c,"candidate_groups") else {}),
                competition_groups=tuple(x for x in c.competition_groups if x[:2] in local)))
    return result, "complete_declared_mechanism_or_linkage_tests"


def acquisition_basis(check):
    """Record intended test types and actual admitted source references."""
    capabilities=getattr(check,"candidate_read_capabilities",())
    kinds=sorted({c.kind for c in capabilities})
    # Keep typed scope and obligation provenance after admission. These are
    # declarations from the validator, not an outcome or a new priority.
    scoped=sorted((dict(scope=list(c.scope),validator=c.validator,predicate=c.predicate,
                        candidate=c.candidate,condition=c.condition,kind=c.kind,
                        basis_refs=list(c.basis_refs),batch_members=len(c.goal))
                   for c in capabilities if check.signature in c.goal),
                  key=lambda d:(d["scope"],d["validator"],d["predicate"],d["candidate"],
                                d["condition"],d["kind"],d["basis_refs"],d["batch_members"]))
    return {"basis_refs": list(check.evidence_refs),
            "scoped_capabilities": scoped,
            "declared_tests": sorted({kind for _, _, kind in check.condition_groups}),
            "cdea_read_capability_kinds": kinds or ["unknown"],
            "declared_competition_test": bool(check.competition_groups),
            "declared_decision_test": bool(check.decision_groups),
            "role": check.role}


def comparison_context(ledger, records,*,compact=False):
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
    if compact:
        return ("\n\n## CDEA mechanism-oriented evidence use\n"
                +json.dumps(links,ensure_ascii=False,separators=(",",":"))) if links else ""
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


MAX_COMPARISON_ROWS = 8
MAX_REFS_PER_POLARITY = 4


def local_evidence_view(evaluated, ledger):
    """Project existing observation-derived local tests, not ASRS decisions.

    No submitted draft, exclusion result, ranking or acceptance condition is
    used. A reference counts only if it exists as an observed receipt.
    Keep unsupported and contradicted local tests visible; no implicit
    inference that missing evidence refutes a hypothesis.
    """
    observed = {e["step"] for e in ledger.entries
                if e.get("status") == "observed" and not e.get("error")}
    rows = []
    for candidate, info in evaluated:
        if candidate.scope != "snapshot" or info.get("candidate_source") != "observed":
            continue
        tests = {}
        for label, finding in (("object", candidate.binding),
                               ("mechanism", candidate.mechanism),
                               ("symptom_link", candidate.linkage)):
            groups = {"support_refs": finding.positive,
                      "counter_refs": finding.negative,
                      "conflict_refs": finding.source_conflicts}
            tests[label] = {}
            for key, refs in groups.items():
                valid = sorted(set(refs) & observed)
                if valid:
                    tests[label][key] = valid[:MAX_REFS_PER_POLARITY]
                    if len(valid) > MAX_REFS_PER_POLARITY:
                        tests[label][key + "_omitted"] = len(valid) - MAX_REFS_PER_POLARITY
                if set(refs) - observed:
                    tests[label][key + "_unverified_count"] = len(set(refs) - observed)
        if not any(tests.values()):
            continue
        rows.append({"hypothesis": candidate.identity, "local_test_receipts": tests})
    # Stable ordering only, not likelihood or evidence-based ranking.
    rows.sort(key=lambda row: row["hypothesis"])
    return {"scope": "bounded_observation_derived_local_test_index_not_candidate_ranking",
            "hypotheses": rows[:MAX_COMPARISON_ROWS],
            "additional_hypotheses_not_indexed": max(0, len(rows)-MAX_COMPARISON_ROWS)}


def local_evidence_prompt(view,*,compact=False):
    # Identity alone cannot distinguish mechanisms for the same object.
    # Suppress the entire redundant hypothesis enumeration only when every
    # indexed row has the same positive identity receipts, no local test
    # results, no conflict/negative/unverified references, and no omitted
    # hypotheses. Preserve all other views and all original observations.
    rows=view["hypotheses"]
    if not rows:
        return ""
    tests=[r["local_test_receipts"] for r in rows]
    identity=[t["object"] for t in tests]
    if (len(rows)>1 and not view["additional_hypotheses_not_indexed"]
            and all(not t["mechanism"] and not t["symptom_link"] for t in tests)
            and all(set(o)=={"support_refs"} and o["support_refs"] for o in identity)
            and all(o==identity[0] for o in identity[1:])):
        # Require the same explicitly scoped target, not merely identical
        # receipt IDs in a multi-object inventory.
        targets=[r["hypothesis"].partition("@")[2] for r in rows]
        if targets[0] and all(target==targets[0] for target in targets):
            return ""
    if compact:
        return "\n\n## CDEA local mechanism evidence comparison\n"+json.dumps(view,ensure_ascii=False,separators=(",",":"))
    return ("\n\n## CDEA local mechanism evidence comparison\n"
            "The following is a bounded index of existing observation-derived test inputs. "
            "Hypotheses are not recommendations or exhaustive alternatives. "
            "Inspect referenced original receipts, including counter-evidence and conflicts; "
            "an empty test entry means no indexed evidence, not that the hypothesis is false. "
            "Before choosing the next investigation, distinguish object identity, local mechanism "
            "and symptom linkage. Compare actual source operations, configuration, logs or metrics "
            "where available; do not rank by the number of references. "
            "Use only the original diagnostic output protocol. No acceptance decision is made here.\n"
            + json.dumps(view, ensure_ascii=False, separators=(",", ":")))
