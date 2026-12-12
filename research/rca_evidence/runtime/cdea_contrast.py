"""Observation-conditioned CDEA ranking of already admitted alternatives.

Only rank within the same binding test or among complete source batches.
An opportunity is neither a forecast of the return nor a causal finding.
This layer has no draft, score, benchmark path or stopping authority.
"""
from contextlib import contextmanager
from contextvars import ContextVar

from asrs_code_defect import app_binding
from cdea_observation_goals import resource_comparison_goals
from code_semantic_review import effect_context
from performance_code_scope import ledger_source_scope, semantic_source_checks

_ENABLED = ContextVar("native_contrast_ranking", default=True)


@contextmanager
def contrast_mode(enabled):
    """Paired offline ablation. Disable only this ranking layer."""
    if type(enabled) is not bool:
        raise ValueError("Expected a boolean")
    token = _ENABLED.set(enabled)
    try:
        yield
    finally:
        _ENABLED.reset(token)


def enabled():
    return _ENABLED.get()


def _identity_key(check):
    # Exact same independently declared obligation, not just a coincident
    # B flag. Different targets and incomplete AND groups cannot compete.
    if len(check.condition_groups) != 1 or len(check.read_groups) != 1:
        return None
    batch, goal, kind = check.condition_groups[0]
    if (kind != "B" or goal != frozenset({check.signature})
            or check.read_groups[0] != (batch, goal)):
        return None
    args = check.arguments
    if check.tool == "GetAppYAML":
        app = args.get("app_name")
    elif check.tool == "DescribeResource" and args.get("resource_type") == "deployments":
        app = args.get("name")
    else:
        return None
    return (batch, app) if app else None


def _identity_rows(ledger, pool, original):
    key = _identity_key(original)
    if not key:
        return []
    app = key[1]
    dimensions = resource_comparison_goals(ledger).get(app, {})
    if not dimensions or app_binding(ledger, app)[0].verdict != "unknown":
        return []
    rows = []
    for check in pool:
        if _identity_key(check) != key:
            continue
        # Only the manifest has a registered structured configuration
        # projection. A description can still contain useful free text.
        extra = sorted(dimensions) if check.tool == "GetAppYAML" else []
        refs = set(check.evidence_refs)
        for dim in extra:
            refs.update(dimensions[dim])
        rows.append(dict(signature=check.signature, app=app, reads=1,
                         comparison="configuration_vs_observed_demand" if extra else "identity",
                         dimensions=extra, refs=sorted(refs), rank=[len(extra), -1]))
    return rows


def _source_rows(ledger, pool, remaining):
    if not all(c.role == "semantic_comparison_input" and c.tool == "GetSourceCode"
               and not c.condition_groups for c in pool):
        return []
    apps = {c.arguments.get("app_name") for c in pool}
    if len(apps) < 2 or not all(isinstance(a, str) and a for a in apps):
        return []
    dimensions = resource_comparison_goals(ledger)
    rows = []
    for app in sorted(apps):
        members = [c for c in pool if c.arguments["app_name"] == app]
        group = frozenset(c.signature for c in members)
        expected = semantic_source_checks(ledger, app, None)
        if (not expected or len(group) > remaining or len(expected) != len(group)
                or {c.arguments["file_path"] for c in members} !=
                   {o["arguments"]["file_path"] for o in expected}
                or any(c.read_groups != ((group, group),) for c in members)):
            return []  # Do not change the selection on a partial or overlapping pool.
        effect = effect_context(ledger, app)
        binding = app_binding(ledger, app)[0]
        if (binding.verdict in ("refuted", "conflict")
                or effect["status"] in ("conflicting_effect_observations", "effect_context_limit")):
            return []
        positive = [e for e in effect["effects"] if e["effect_eligible"]]
        typed = {cause for e in positive for cause in e.get("compatible_code_causes", ())}
        dims = dimensions.get(app, {})
        refs = set(binding.positive) | {e["ref"] for e in positive}
        for dim_refs in dims.values():
            refs.update(dim_refs)
        # Evidence specificity, then number of remaining reads in the
        # complete group. More file paths or repeated effects earn no bonus.
        scoped = binding.verdict == "supported"
        level = 2 if scoped and (dims or typed) else 1 if scoped and positive else 0
        for c in members:
            rows.append(dict(signature=c.signature, app=app, reads=len(group),
                             comparison=("inventory_only", "source_vs_scoped_effect",
                                         "source_vs_typed_effect")[level],
                             dimensions=sorted(dims), compatible_types=sorted(typed),
                             refs=sorted(refs | set(c.evidence_refs)), rank=[level, -len(group)]))
    return rows


def choose(ledger, checks, feasible, original, remaining):
    """Return a preference within a complete, same-stage pool or abstain."""
    if not enabled() or len(feasible) < 2 or any(
            c.decision_groups or c.competition_groups
            or any(k != "B" for _, _, k in c.condition_groups) for c in checks):
        return None
    pool = [c for c in checks if c.signature in feasible]
    prior = next((c for c in pool if c.signature == original), None)
    if not prior:
        return None
    if prior.condition_groups:
        rows = _identity_rows(ledger, pool, prior)
    else:
        rows = _source_rows(ledger, pool, remaining)
    if len(rows) < 2 or not any(r["rank"][0] for r in rows):
        return None
    observed = {e["step"] for e in ledger.entries if e["status"] == "observed" and not e.get("error")}
    if not all(row["refs"] and set(row["refs"]) <= observed for row in rows):
        return None
    best = max(row["rank"] for row in rows)
    winners = {row["signature"] for row in rows if row["rank"] == best}
    selected = original if original in winners else min(winners)
    return dict(previous=original, selected=selected, changed=selected != original,
                alternatives=rows, scope="input_opportunity_not_verified_discrimination")


def observe(ledger, check, read, preference):
    """Check the actual charged receipt separately from the nominal opportunity."""
    from cdea_comparison_inputs import resource_configuration
    row = next(r for r in preference["alternatives"] if r["signature"] == check.signature)
    receipt = read.get("receipt") or {}
    if (read.get("status") != "read" or not ledger.entries or receipt != ledger.entries[-1]
            or receipt.get("status") != "observed" or receipt.get("error")
            or receipt.get("tool") != check.tool or receipt.get("args") != check.arguments):
        return {"status":"unverified_return"}
    app = row["app"]
    result = {"ref":receipt["step"], "status":"observed", "app":app}
    if check.tool == "GetSourceCode":
        result["source_scope"] = ledger_source_scope(ledger, app)["status"]
    else:
        result["binding"] = app_binding(ledger, app)[0].verdict.value
        if check.tool == "GetAppYAML":
            config = resource_configuration(ledger.raw(receipt["step"]), ledger.namespace, app)
            result["projected_dimensions"] = [d for d in row["dimensions"] if any(
                key.startswith(("limits_"+d+"_", "requests_"+d+"_")) for c in config for key in c)]
    return result


def entry_comparison(ledger, ranked):
    """Prefer a log channel that can contrast independently observed targets.

    Keep the leading question family fixed. A path is eligible only for a
    failed entry and a bound endpoint with an actual scoped anomaly. Distinct
    endpoints, not repeated paths or volume, determine whether a pair exists.
    """
    if not enabled() or len(ranked) < 2:
        return None
    group = [b for b in ranked if b["goal"] == ranked[0]["goal"]]
    if len(group) < 2 or any(len(b["plan"][1]) != 1 or
                             b["plan"][1][0].tool != "GetErrorLogs" for b in group):
        return None
    from asrs_scheduling import observed_rows
    from incident_path_witness import witnesses, directed_paths
    observations = []
    targets = set()
    for e, raw in observed_rows(ledger):
        if e.get("error") or e["tool"] not in ("GetAlerts", "GetServiceDependencies"):
            continue
        observations.append(dict(ref=e["step"], tool=e["tool"], arguments=e["args"],
                                 observation=raw, observation_sha256=e["observation_sha256"]))
        root = e["args"].get("service_name")
        if e["tool"] == "GetServiceDependencies" and isinstance(root, str):
            targets.update(p[-1] for p in directed_paths(raw, root))
    by_entry = {}
    for target in sorted(targets):
        paths = witnesses(observations, target)
        if not paths:
            continue
        binding = app_binding(ledger, target)[0]
        if binding.verdict != "supported":
            continue
        effects = effect_context(ledger, target)
        refs = {e["ref"] for e in effects["effects"] if e["effect_eligible"]}
        if not refs:
            continue
        for w in paths:
            basis = refs | binding.positive | {w["dependency_ref"], w["incident_ref"]}
            by_entry.setdefault(w["entry"], {})[target] = sorted(basis)
    rows = []
    for b in group:
        entry = b["plan"][1][0].arguments["service_name"]
        rows.append(dict(entry=entry, targets=by_entry.get(entry, {})))
    # A binary preference avoids rewarding a large generic fan-out.
    for batch, row in zip(group, rows):
        if len(row["targets"]) >= 2:
            return batch, dict(previous=rows[0]["entry"], selected=row["entry"],
                               alternatives=rows, scope="possible_paths_not_request_execution")
    return None
