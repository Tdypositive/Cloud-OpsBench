"""Shared observation projection. Never selects reads or decides acceptance."""
from asrs_scheduling import observed_rows


def scope_questions(context):
    """Retain competing scope and mechanism questions for aggregate alerts.

    Only an intact validated alert envelope can establish cross-scope
    co-observation. Different scopes are not a logical contradiction.
    No inference of packet loss, network RTT, or service-to-node binding.
    """
    if context["status"]!="observed_aggregate" or context["source_conflicts"]:
        return []
    rows=context["rows"]
    result=[]
    for window in sorted({r["window"] for r in rows}):
        local=[r for r in rows if r["window"]==window]
        nodes=sorted({r["target"] for r in local if r["target"].startswith("node/")
                      and "tcp_retransmission" in r["categories"]})
        apps=sorted({r["target"] for r in local if r["target"].startswith("app/")
                     and "service_latency" in r["categories"]})
        # Compare shared placement even without a node alert when several
        # slow services share a window with a traffic-rate anomaly. This
        # opens a context question only. It cannot veto local inquiries.
        shared = len(apps) > 1 and any(
            r["target"].startswith("app/") and "traffic_rate_drop" in r["categories"]
            for r in local)
        if apps and (nodes or shared):
            result.append({"kind":"Conflict" if nodes else "Coverage","goal":"explain_network_scope_and_mechanism",
                           "basis_refs":[context["source_ref"]],"window":window,
                           "retransmission_scopes":nodes,"latency_scopes":apps,
                           "scope":"co_observed_distinct_aggregates_not_logical_conflict",
                           "limits":["retransmission_not_packet_loss_rate",
                                     "application_latency_not_network_rtt",
                                     "traffic_rate_drop_not_packet_loss",
                                     "topology_not_executed_request_path"]})
    return result


def placement_context(ledger):
    """Join exact Pod identities from displayed labels and placement tables.

    This is snapshot scope context, not service routing, traffic attribution
    or time-aligned request evidence. Reject conflicting values; never infer
    app identity from a Pod name prefix.
    """
    import re
    from observation_helpers import resource_type, label_map, RESOURCE_NAME
    labels, nodes, refs, conflicts = {}, {}, set(), set()
    for e,raw in observed_rows(ledger):
        a=e["args"]
        if (e.get("error") or not getattr(ledger,"namespace",None) or e["tool"]!="GetResources" or resource_type(a)!="pods"
                or a.get("namespace")!=ledger.namespace or a.get("name")
                or a.get("label_selector") or a.get("field_selector")):
            continue
        lines=raw.strip().splitlines()
        if not lines:
            continue
        header=lines[0].split()
        if header[:5]!=["NAME","READY","STATUS","RESTARTS","AGE"]:
            continue
        # Native wide header contains multi-word trailing fields. NODE is
        # before those fields. LABELS, when displayed, is the last column.
        node_col=header.index("NODE") if header[:7]==["NAME","READY","STATUS","RESTARTS","AGE","IP","NODE"] else None
        has_labels=header[-1]=="LABELS"
        if node_col is None and not has_labels:
            continue
        seen=set()
        table=[]
        valid=True
        for line in lines[1:]:
            parts=line.split()
            if (len(parts)<(8 if node_col is not None and has_labels else 7 if node_col is not None else 6) or not re.fullmatch(RESOURCE_NAME,parts[0])
                    or parts[0] in seen):
                valid=False
                break
            seen.add(parts[0])
            if parts[2]!="Running":
                continue
            app=(label_map(parts[-1]) or {}).get("app") if has_labels else None
            node=parts[node_col] if node_col is not None and len(parts)>node_col else None
            table.append((parts[0],app,node))
        if not valid or not table:
            continue
        refs.add(e["step"])
        for pod,app,node in table:
            for store,value in ((labels,app),(nodes,node)):
                if not isinstance(value,str) or not re.fullmatch(RESOURCE_NAME,value):
                    continue
                if pod in store and store[pod]!=value:
                    conflicts.add(pod)
                store[pod]=value
    mapped={}
    for pod in sorted((labels.keys() & nodes.keys()) - conflicts):
        mapped.setdefault("app/"+labels[pod],set()).add("node/"+nodes[pod])
    return {"app_nodes":{app:sorted(ns) for app,ns in sorted(mapped.items())},
            "basis_refs":sorted(refs),"conflicting_pod_count":len(conflicts),
            "labels_observed":bool(labels),"nodes_observed":bool(nodes),
            "scope":"joined_displayed_pod_label_and_node_not_service_routing"}


def node_origins(question, placement):
    """Keep direct signal and indirect deployment origins distinct per window."""
    origins = {node: ["tcp_retransmission"] for node in question["retransmission_scopes"]}
    for app in question["latency_scopes"]:
        for node in placement["app_nodes"].get(app, ()):
            origins.setdefault(node, []).append("placement_of:" + app)
    return dict(sorted(origins.items()))
