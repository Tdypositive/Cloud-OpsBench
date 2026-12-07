"""Bounded competing-hypothesis investigation; never establishes coverage.

Only validator-produced scope keys and admitted observations may link rivals.
Local refutation is diagnostic information, not an exhaustive X certificate.
"""
import json

from cdea_actions import select_check, validated_arguments


def rival_read_set(details):
    """Prefer local missing evidence; only then investigate capture context."""
    checks = details.get("next_checks", [])
    if checks:
        return checks, bool(details.get("all_next_checks_required")), "local_condition"
    return details.get("competition_next_checks", []), False, "capture_context_only"


def competition_gaps(evaluated, proposed, ledger, registry, attempted, remaining):
    lead = next(((c, info) for c, info in evaluated if c.identity == proposed), None)
    report = {"scope": "bounded_known_rivals_not_exhaustive_exclusion",
              "proposed": proposed, "eligible_rivals": [], "rivals": [],
              "coverage": "unverified", "coverage_read_available": False,
              "coverage_limits": [], "active": False}
    if lead is None:
        report["reason"] = "lead_not_evaluated"
        return report
    candidate, info = lead
    scope = info.get("competition_scope_key")
    expected = set(info.get("known_rival_causes", []))
    report.update(coverage=info.get("coverage", "unverified"),
                  coverage_limits=info.get("coverage_limits", []),
                  scope_key=scope, known_rival_causes=sorted(expected))
    if (candidate.scope != "snapshot" or
            not all(candidate.conditions[k] == "supported" for k in "BML")
            or candidate.conditions["X"] != "unknown"):
        report["reason"] = "lead_not_local_bml_with_unknown_x"
        return report
    report["active"] = True
    if not scope or not expected:
        report["reason"] = "no_bound_competitor_family"
        return report
    attempted = set(attempted)
    by_cause = {}
    for rival, details in evaluated:
        cause = rival.identity.split("@", 1)[0]
        if (rival.scope != candidate.scope or cause not in expected or
                details.get("competition_scope_key") != scope):
            continue
        by_cause.setdefault(cause, []).append((rival, details))
    for cause in sorted(expected):
        matched = by_cause.get(cause, [])
        if len(matched) != 1:
            report["rivals"].append({"cause": cause, "state": "not_bound" if not matched else "ambiguous_identity",
                                     "candidate_ids": sorted(c.identity for c, _ in matched)})
            continue
        rival, details = matched[0]
        local = {k: rival.conditions[k] for k in "BML"}
        unknown = [k for k, v in local.items() if v == "unknown"]
        row = {"cause": cause, "candidate": rival.identity, "local_conditions": local,
               "unknown_conditions": unknown, "offered": 0, "admitted_distinct_reads": 0,
               "required_together": bool(details.get("all_next_checks_required")),
               "nominal_reads_to_batch": None}
        if details.get("capture_counterwitness"):
            row["capture_counterwitness"] = details["capture_counterwitness"]
        if "conflict" in local.values() or rival.conditions["X"] == "conflict":
            row["state"] = "conflicting_evidence"
        elif "refuted" in local.values():
            row["state"] = "locally_refuted_not_global_exclusion"
        elif not unknown:
            row["state"] = "local_bml_supported"
        else:
            checks, together, read_scope = rival_read_set(details)
            row.update(required_together=together, read_scope=read_scope)
            keys, rejected = set(), 0
            for offer in checks:
                _, admitted = select_check([offer], ledger, registry)
                if not admitted:
                    rejected += 1
                    continue
                wire = admitted[0]
                args = validated_arguments(wire["tool"], wire["arguments"], registry, ledger.namespace)
                if args is None:
                    rejected += 1
                    continue
                key = json.dumps([wire["tool"], args], sort_keys=True)
                if key in attempted:
                    rejected += 1
                    continue
                keys.add(key)
            row.update(offered=len(checks), admitted_distinct_reads=len(keys), rejected_offers=rejected)
            complete = bool(keys) and (not row["required_together"] or not rejected)
            cost = (len(keys) if row["required_together"] else 1) if complete else None
            row["nominal_reads_to_batch"] = cost
            if not checks:
                row["state"] = ("unknown_capture_counterwitness_only" if row.get("capture_counterwitness")
                                else "unknown_no_validated_offer")
            elif not complete:
                row["state"] = "unknown_no_admitted_batch"
            elif cost > remaining:
                row["state"] = "unknown_budget_blocked"
            else:
                row["state"] = "unknown_current_read_available"
                report["eligible_rivals"].append(rival.identity)
        report["rivals"].append(row)
    report["eligible_rivals"].sort()
    report["reason"] = ("known_rival_read_available" if report["eligible_rivals"]
                        else "no_admitted_known_rival_batch")
    return report
