"""Node identity in observable ASRS. No network mechanism attribution."""
from dataclasses import replace

from asrs_decision import Finding
from asrs_performance import NODE_CAUSES, performance_context
from network_scope import placement_context, scope_questions, node_origins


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
    questions = scope_questions(performance_context(ledger, observable=True))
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
                      scope="snapshot_node_identity_only", mechanism_verified=False)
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
