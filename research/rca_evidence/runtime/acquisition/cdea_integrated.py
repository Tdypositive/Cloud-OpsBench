"""CDEA v2. Read the current ledger only. Return one optional action or a scoped comparison."""

import hashlib

from asrs_scheduling import ANTI
import cdea_gap_guidance as gap
from cdea_actions import select_check, validated_arguments
from cdea_candidate_sets import usable_refs
from cdea_conditional import compact
from cdea_filters import packet as filter_packet
from cdea_scoped_checks import anti_path, description, route
from cdea_topology import scope, topology
from cdea_workload_checks import agreement, annotate, discovery
from observation_helpers import resource_type

POLICY = "scoped_evidence_guidance_v2"
ADDRESS_POLICY = "scoped_address_guidance_v3"
PENDING_POLICY = "pending_dependency_v1"
EARLY_POLICY = "pending_early_binding_v1"
EMPTY = ([], "no_admissible_check")


def proposal(ledger, registry, choice, refs=()):
    if not choice or not choice[1]:
        return EMPTY
    goal, wire = choice
    check, _ = select_check([wire], ledger, registry)
    if not check:
        return EMPTY
    tool = check["tool"]
    key = gap.identity(tool, validated_arguments(tool, check["arguments"], registry, ledger.namespace))
    for e in ledger.entries:
        args = validated_arguments(e["tool"], e["args"], registry, ledger.namespace)
        if args is not None and gap.identity(e["tool"], args) == key:
            return EMPTY
    return [dict(goals=[goal], check=check, refs=sorted(set(refs) | {check["basis"]}))], "offer"


def compare_filters(facts):
    # Only include present restrictions. Zero counts for absent filters can suggest false rivals.
    keys = sorted(k for k, count in facts["blocked"].items() if count)
    msg = dict(
        refs=facts["refs"],
        pod_step=facts["pod_step"],
        scope=facts["scope"],
        nodes=facts["nodes"],
        blocked={k: facts["blocked"][k] for k in keys},
        passing_if_only_this_filter_is_relaxed={k: facts["alone"][k] for k in keys},
        minimal_relaxations=facts["minimal"],
        limit=facts["limit"],
    )
    if "selector" in keys:
        msg["matching_selector"] = facts["nodes"] - facts["blocked"]["selector"]
    if "cordon" in keys:
        msg["distinction"] = "Count the unschedulable taint once as the cordon signal."
    if "ordinary_taint" not in keys:
        msg["ordinary_taint_blockers_observed"] = 0
    return [msg], "reuse"


def decide(ledger, registry, *, address=False):
    rows, reason = gap.frontier(ledger, registry)
    if reason in ("conflict", "unresolved_tie"):
        return rows, reason

    # Avoid extra controller/node requests when the question is already answerable locally.
    facts = filter_packet(ledger)
    if facts and ledger.entries[-1]["step"] in facts["refs"]:
        placement_only = reason != "offer" or all(
            r["goals"] == ["owner_binding"] or resource_type(r["check"]["arguments"]) in ("node", "nodes")
            for r in rows
        )
        if placement_only:
            # A single independently sufficient relaxation needs no competitive comparison.
            if len(facts["minimal"]) == 1 and len(facts["minimal"][0]) == 1:
                return rows, reason
            return compare_filters(facts)

    bound = scope(ledger)
    if bound and bound["other"] == ANTI:
        report, missing = topology(ledger, bound)
        if report:
            test = compact(report, len(bound["nodes"]), bound["p"][0])
            if test and ledger.entries[-1]["step"] in test["refs"]:
                return [test], "reuse"
            if report["result"] == "open" and missing and reason == "no_admissible_check":
                ref, name = missing
                return proposal(
                    ledger,
                    registry,
                    description(
                        ledger,
                        registry,
                        "excluded_domain",
                        "pod",
                        name,
                        ref,
                        "Would required anti-affinity still block this domain if nodes were enabled?",
                    ),
                    report["refs"],
                )
            if test:
                return rows, reason
    if reason != "no_admissible_check":
        return rows, reason

    shared = agreement(ledger, registry, "direct")
    if shared:
        return proposal(ledger, registry, ("shared_binding", shared))

    # A concrete failure in an active controller takes precedence over a broad inventory.
    supported = any(all(c.conditions.get(k) == "supported" for k in "BM") for c, _ in ledger.evaluated)
    choice = None
    if not supported and all(
        getattr(registry.get(k), "args_schema", None) for k in ("GetResources", "DescribeResource")
    ):
        choice = discovery(ledger, registry)
        if choice and choice[0] != "coverage":
            return proposal(ledger, registry, choice)
    anti = anti_path(ledger, registry)
    if anti:
        return proposal(ledger, registry, anti)
    logs = [n["ref"] for n in annotate(ledger) if n["code"] == "lookup"]
    if logs and not supported:
        if address:
            from cdea_address_comparison import compare
            comparison = compare(ledger)
            if comparison:
                return [comparison], "reuse"
        action, delta = route(ledger, registry)
        if delta and ledger.entries[-1]["step"] in delta["refs"]:
            return [
                dict(
                    refs=delta["refs"],
                    limit=delta["limit"],
                    observation="Backend environment port differs from the captured Service. "
                    "Verify actual client use before attribution.",
                )
            ], "reuse"
        return proposal(ledger, registry, action, logs)
    if choice and choice[0] == "coverage":
        return proposal(
            ledger, registry, choice, [e["step"] for e in ledger.entries if e["tool"] == "GetAlerts"]
        )
    return EMPTY


def repeated(old, new):
    if "check" in old or "check" in new:
        if "check" not in old or "check" not in new:
            return False
        return all(old["check"][k] == new["check"][k] for k in ("tool", "arguments"))

    # An owner lookup can strengthen provenance without changing any comparison.
    def content(p):
        return {k: v for k, v in p.items() if k not in ("refs", "scope", "other_open_goals")}

    return content(old) == content(new)


def matches(entry, name, args, raw, error):
    return (
        not error
        and raw
        and entry["tool"] == name
        and entry["args"] == args
        and entry["observation_sha256"] == hashlib.sha256(raw.encode()).hexdigest()
    )


def pending_decision(ledger, registry, *, early=False):
    """Extend a fresh comparison or a quiet owner gap. Never displace an action."""
    from pending_evidence import PendingLedger, dependency_check, owner_check
    if not isinstance(ledger, PendingLedger):
        raise ValueError("Pending guidance requires a pending evidence ledger")
    rows, reason = decide(ledger, registry, address=True)
    if reason == "no_admissible_check":
        shared = owner_check(ledger, registry, early=early)
        if shared:
            goal, wire, refs = shared
            return proposal(ledger, registry, (goal, wire), refs)
    if reason == "reuse" and len(rows) == 1 and "template_edge" in rows[0]:
        choice = dependency_check(ledger, registry, rows[0])
        offers, status = proposal(ledger, registry, choice, rows[0]["refs"])
        if status == "offer":
            return [dict(rows[0], **offers[0])], status
    return rows, reason


def _early_repeat(old, new):
    """Allow one updated notice only when a matching template adds evidence."""
    if not repeated(old, new):
        return False
    return not (old.get("goals") == ["probe_pod_binding"]
                and new.get("goals") == ["probe_template_binding"]
                and old["check"]["basis"] == new["check"]["basis"]
                and old["refs"] == [old["check"]["basis"]]
                and len(new["refs"]) == 2 and set(old["refs"]) < set(new["refs"]))


def _policy(address, pending, early):
    if type(early) is not bool or (early and pending is not True):
        raise ValueError("Early binding requires pending guidance")
    if type(pending) is not bool or (pending and address is not True):
        raise ValueError("Pending guidance requires v3 address comparison")
    if early:
        return EARLY_POLICY
    return PENDING_POLICY if pending else ADDRESS_POLICY if address else POLICY


def advance(acquisition, history, *, address=False, pending=False, early=False):
    def planner(ledger, registry):
        rows, reason = (pending_decision(ledger, registry, early=early) if pending
                        else decide(ledger, registry, address=address))
        if reason in ("offer", "reuse"):
            refs = set(rows[0]["refs"])
            if not refs or not refs <= usable_refs(ledger):
                return EMPTY
            steps = {s.step_id: s for s in history if s.action_type == "tool"}
            for e in ledger.entries:
                if e["step"] in refs:
                    s = steps.get(e["step"])
                    if not s or not matches(e, s.action_name, s.action_input, s.observation, s.error):
                        return EMPTY
        return rows, reason

    return gap.advance(acquisition, history, policy=_policy(address, pending, early), planner=planner,
                       repeated=_early_repeat if early else repeated)


def verify(trace, ledger, records, *, address=False, pending=False, early=False):
    gap.verify(trace, ledger, records, policy=_policy(address, pending, early))
    steps = {s["step_id"]: s for s in trace["steps"] if s["action_type"] == "tool"}
    entries = {e["step"]: e for e in ledger}
    seen = []
    duplicate = _early_repeat if early else repeated
    for row in records:
        packet = row["packet"]
        if not packet:
            continue
        if row["reason"] != "carry":
            if any(duplicate(old, packet) for old in seen):
                raise ValueError("Duplicate evidence guidance")
            seen.append(packet)
        for ref in packet["refs"]:
            s = steps.get(ref)
            if not s or not matches(
                entries[ref], s["action_name"], s["action_input"], s.get("observation"), s.get("error")
            ):
                raise ValueError("Evidence guidance source mismatch")
