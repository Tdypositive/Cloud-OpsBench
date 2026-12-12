"""Node identity in observable ASRS. No network mechanism attribution."""
from dataclasses import replace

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


def assess_nodes(ledger, evaluated, proposed):
    """Require direct node scope and independent placement of a slow service.

    B binds a named node in a snapshot only. Even two agreeing channels do
    not measure packet loss or path latency. Keep M, L and X untouched.
    Only the submitted node may request an outstanding placement batch.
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
        if placement["conflicting_pod_count"]:
            report["status"] = "conflicting_placement"
        elif joined and refs and all(type(r) is int and r for r in refs | set(joined[0]["alert_refs"])):
            report["status"] = "corroborated_node_identity"
            binding = Finding(positive=frozenset(refs | set(joined[0]["alert_refs"])))
            candidate = replace(candidate, binding=binding)
            info = dict(info, conditions={**info["conditions"], "B":dict(
                verdict="supported", positive=sorted(binding.positive), negative=[], source_conflicts=[])})
        else:
            report["status"] = "uncorroborated_node_scope"
            if direct and candidate.identity == proposed and not info.get("next_checks"):
                from cdea_diagnostic_goals import placement_offers
                offers = placement_offers(ledger)
                if offers:
                    info = dict(info, next_checks=offers, next_check_obligations=["B"],
                                all_next_checks_required=True)
                    report["status"] = "placement_inputs_pending"
        updated.append((candidate, dict(info, node_scope_assessment=report)))
    return updated
