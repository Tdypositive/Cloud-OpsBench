"""Node identity in observable ASRS. No network mechanism attribution."""
from dataclasses import replace
import re

from asrs_scheduling import observed_rows, check

from asrs_decision import Finding
from asrs_performance import NODE_CAUSES, performance_context
from network_scope import placement_context, scope_questions, node_origins


def network_mechanism_context(context, placement, target):
    """Compare observed scopes without inventing mechanism measurements.

    Distinguish direct node alerts, uniquely displayed service placements,
    shared placements and unknown placements. These are descriptive signals,
    not independent votes or time-aligned traffic-path evidence. Both delay
    and loss may produce the displayed TCP/application symptoms.
    """
    result = dict(status="unverified_alert_scope", windows=[],
                  direct_delay_measurement=False, direct_loss_measurement=False,
                  mechanism_distinguished=False,
                  limits=["tcp_retransmission_not_packet_loss_rate",
                          "service_latency_not_network_rtt",
                          "traffic_rate_drop_not_packet_loss",
                          "placement_not_executed_request_path",
                          "missing_alert_not_negative_evidence"])
    if context["source_conflicts"] or context["status"] != "observed_aggregate":
        return result
    if placement["conflicting_pod_count"]:
        return dict(result, status="conflicting_placement")
    for question in scope_questions(context):
        origins = node_origins(question, placement)
        if target not in origins:
            continue
        rows = [row for row in context["rows"] if row["window"] == question["window"]]
        node_signals = sorted({category for row in rows if row["target"] == target
                               for category in row["categories"]})
        services = []
        for app in question["latency_scopes"]:
            nodes = placement["app_nodes"].get(app, [])
            if not nodes:
                scope = "placement_unknown"
            elif target not in nodes:
                scope = "other_displayed_node"
            elif len(nodes) == 1:
                scope = "single_displayed_node"
            else:
                scope = "shared_displayed_nodes"
            services.append(dict(app=app, displayed_nodes=nodes, scope=scope,
                categories=sorted({category for row in rows if row["target"] == app
                                   for category in row["categories"]})))
        result["windows"].append(dict(window=question["window"],
            alert_refs=question["basis_refs"], placement_refs=placement["basis_refs"],
            node_signals=node_signals, services=services,
            other_candidate_nodes=sorted(set(origins) - {target})))
    if result["windows"]:
        result["status"] = "indirect_observations_mechanism_undetermined"
    else:
        result["status"] = "no_candidate_window"
    return result


def node_description_binding(ledger, target):
    """An exact named node description binds identity, not network health."""
    name = target.removeprefix("node/")
    def matches(entry):
        args = entry["args"]
        return (entry["tool"] == "DescribeResource"
                and args.get("resource_type") in {"node", "nodes"}
                and args.get("name") == name
                and args.get("namespace") in (None, "", ledger.namespace))
    from cdea_query_identity import resource_query_qualified
    attempts = any(matches(e) and resource_query_qualified(ledger,e["tool"],e["args"]) for e in ledger.entries)
    positive, mismatched = set(), set()
    for e, raw in observed_rows(ledger):
        if not matches(e) or e.get("error") or type(e["step"]) is not int or not e["step"]:
            continue
        names = re.findall(r"(?m)^Name:[ \t]*([^\r\n]+)$", raw)
        required = ("Roles", "Conditions", "Addresses", "Capacity", "Allocatable")
        if len(names) != 1 or not all(len(re.findall(r"(?m)^" + key + r":[^\r\n]*$", raw)) == 1
                                      for key in required):
            continue
        (positive if names[0].strip() == name else mismatched).add(e["step"])
    # Variation in other fields is not a disagreement about node identity.
    if positive and mismatched:
        return Finding(source_conflicts=frozenset(positive | mismatched)), attempts
    return Finding(positive=frozenset(positive)), attempts


def assess_nodes(ledger, evaluated, proposed):
    """Bind an observation-anchored node independently of its fault mechanism.

    B binds a named node in a snapshot only. Even two agreeing channels do
    not measure packet loss or path latency. Keep M, L and X untouched.
    Only the submitted node may request an outstanding scoped identity read.
    """
    def node_row(candidate, info):
        cause, _, target = candidate.identity.partition("@")
        return (candidate.scope == "snapshot" and cause in NODE_CAUSES
                and target.startswith("node/") and info.get("validator") == "snapshot_performance_context"
                and all(v == "unknown" for v in candidate.conditions.values()))

    if not any(node_row(*row) for row in evaluated):
        return evaluated
    context = performance_context(ledger, observable=True)
    questions = scope_questions(context)
    if not questions:
        return evaluated
    placement = placement_context(ledger)
    updated = []
    for candidate, info in evaluated:
        if not node_row(candidate, info):
            updated.append((candidate, info))
            continue
        target = candidate.identity.partition("@")[2]
        windows = []
        for question in questions:
            origins = node_origins(question, placement).get(target, [])
            if origins:
                windows.append(dict(window=question["window"], origins=origins,
                                    alert_refs=question["basis_refs"]))
        direct = [w for w in windows if "tcp_retransmission" in w["origins"]]
        joined = [w for w in direct if any(x.startswith("placement_of:") for x in w["origins"])]
        refs = set(placement["basis_refs"])
        report = dict(windows=windows, placement_refs=sorted(refs),
                      scope="snapshot_node_identity_only", mechanism_verified=False,
                      mechanism_context=network_mechanism_context(context, placement, target))
        description, attempted_description = node_description_binding(ledger, target)
        if windows:
            info = dict(info, native_condition_limits={
                **info.get("native_condition_limits", {}),
                "M": "no_validated_native_network_mechanism_path",
                "L": "no_validated_native_network_effect_path"})
        binding = Finding()
        if description.source_conflicts and windows:
            report["status"] = "conflicting_node_description"
            binding = description
        elif placement["conflicting_pod_count"]:
            report["status"] = "conflicting_placement"
        elif windows and description.positive:
            report["status"] = "independently_described_node_identity"
            binding = description
        elif joined and refs and all(type(r) is int and r for r in refs | set(joined[0]["alert_refs"])):
            report["status"] = "corroborated_node_identity"
            binding = Finding(positive=frozenset(refs | set(joined[0]["alert_refs"])))
        else:
            report["status"] = "uncorroborated_node_scope"
            if direct and candidate.identity == proposed and not info.get("next_checks"):
                from cdea_diagnostic_goals import placement_offers
                offers = placement_offers(ledger)
                if offers:
                    info = dict(info, next_checks=offers, next_check_obligations=["B"],
                                all_next_checks_required=True)
                    report["status"] = "placement_inputs_pending"
            if (windows and candidate.identity == proposed and not attempted_description
                    and not info.get("next_checks")):
                name = target.removeprefix("node/")
                # Indirect candidates must cite a placement return containing
                # the exact node name, not an alert on a different node.
                anchors = set(refs) | {r for w in windows for r in w["alert_refs"]}
                anchor = next((e["step"] for e, raw in observed_rows(ledger)
                               if e["step"] in anchors and re.search(
                                   r"(?<![\w.-])" + re.escape(name) + r"(?![\w.-])", raw)), None)
                if anchor is not None:
                    info = dict(info, next_checks=[check("DescribeResource",
                        {"resource_type": "nodes", "name": name},
                        anchor, "An exact named node description confirms object identity only.",
                        "An unavailable or malformed description does not refute a network mechanism.")],
                        next_check_obligations=["B"])
                    report["status"] = "node_identity_read_pending"
        if binding.positive or binding.source_conflicts:
            candidate = replace(candidate, binding=binding)
            info = dict(info, conditions={**info["conditions"], "B":dict(
                verdict=binding.verdict.value, positive=sorted(binding.positive),
                negative=[], source_conflicts=sorted(binding.source_conflicts))})
        updated.append((candidate, dict(info, node_scope_assessment=report)))
    return updated
