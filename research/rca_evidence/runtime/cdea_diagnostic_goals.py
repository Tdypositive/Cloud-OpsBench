"""Observation-grounded diagnostic questions for CDEA only.

A question is an unresolved comparison, not a candidate verdict, a
probability, or a stopping rule. Never read metadata, labels or future
observations. A listed file is a feasible input, not evidence of relevance.
"""
import json
from asrs_scheduling import observed_rows, check
from asrs_performance import performance_context
from cdea_observation_goals import resource_comparison_goals
from code_semantic_review import effect_context
from incident_path_witness import witnesses
from performance_code_scope import listed_paths, ledger_source_scope
from asrs_code_defect import app_binding


def incident_questions(ledger):
    """Actual request failures and already displayed possible paths.

    A static path creates a question about association, never an observed
    request trace. Do not infer reachability from unrelated names.
    """
    rows = [{"ref":e["step"],"tool":e["tool"],"arguments":e["args"],
             "observation":raw,"observation_sha256":e["observation_sha256"]}
            for e,raw in observed_rows(ledger)
            if e["tool"] in {"GetAlerts","GetServiceDependencies"}]
    apps = {e["args"].get("app_name") for e,raw in observed_rows(ledger)
            if e["tool"]=="ListCodeFiles" and listed_paths(raw,e["args"].get("app_name"))}
    questions = []
    for app in sorted(apps):
        if app_binding(ledger,app)[0].verdict!="supported":
            continue
        if ledger_source_scope(ledger,app)["status"]!="all_listed_sources_observed":
            continue
        for w in witnesses(rows,app):
            q={"kind":"Missing","goal":"request_effect_association","entry":w["entry"],
               "target":app,"basis_refs":[w["incident_ref"],w["dependency_ref"]],
               "scope":"possible_dependency_path_not_executed_request"}
            if q not in questions:
                questions.append(q)
    return questions


def incident_log_offers(ledger):
    """Read a positive request-error entry's missing log channel once.

    Both the request error and directed path must already be observed.
    The ordinary registered-tool, scope, novelty and budget gate still
    admits the concrete offer. Missing logs do not exclude a mechanism.
    """
    attempted={e["args"].get("service_name") for e in ledger.entries
               if e["tool"]=="GetErrorLogs" and e["args"].get("namespace")==ledger.namespace}
    result={}
    for q in incident_questions(ledger):
        entry=q["entry"]
        if entry not in attempted:
            result.setdefault(entry,check("GetErrorLogs",
                {"namespace":ledger.namespace,"service_name":entry},q["basis_refs"][0],
                "The request entry log may identify the failed operation or downstream error.",
                "An unavailable or generic log does not resolve the incident association."))
    return [result[k] for k in sorted(result)]


def request_entry_questions(ledger):
    """A positive request failure opens an incident-level comparison.

    The entry service is the observed impact location, not necessarily
    the failing component. Read its error channel before speculative
    downstream object discovery. No inferred service identity, cause,
    dependency edge or request execution path.
    """
    from asrs_scheduling import same_read
    from incident_path_witness import request_rows
    ref,raw=same_read([(e["step"],raw) for e,raw in observed_rows(ledger)
                      if e["tool"]=="GetAlerts" and not e["args"]])
    if type(ref) is not int or not isinstance(raw,str):
        return []
    entries={}
    for row in request_rows(raw):
        entries.setdefault(row["entry_service"],set()).add(
            (row["request_method"],row["business_action"],row["url"]))
    return [{"kind":"Missing","goal":"request_entry_error_context","entry":entry,
             "basis_refs":[ref],"distinct_request_operations":len(operations),
             "scope":"observed_impact_entry_not_fault_object"}
            for entry,operations in sorted(entries.items())]


def early_request_log_offers(ledger):
    """One novel entry-error channel, not a full speculative topology walk.

    If a bound source investigation is already complete, use the existing
    association path rather than displacing its material continuation.
    """
    apps={e["args"].get("app_name") for e,raw in observed_rows(ledger)
          if e["tool"]=="ListCodeFiles" and listed_paths(raw,e["args"].get("app_name"))}
    if any(app_binding(ledger,app)[0].verdict=="supported"
           and ledger_source_scope(ledger,app)["status"]=="all_listed_sources_observed"
           for app in apps):
        return []
    attempted={e["args"].get("service_name") for e in ledger.entries
               if e["tool"]=="GetErrorLogs" and e["args"].get("namespace")==ledger.namespace}
    return [check("GetErrorLogs",{"namespace":ledger.namespace,"service_name":q["entry"]},
                  q["basis_refs"][0],
                  "The affected request entry log may distinguish the failing operation or downstream error from infrastructure symptoms.",
                  "An empty, failed or nonspecific return leaves the fault scope and mechanism unresolved.")
            for q in request_entry_questions(ledger) if q["entry"] not in attempted]


def network_questions(ledger):
    """Retain competing scope and mechanism questions for aggregate alerts.

    Only an intact validated alert envelope can establish cross-scope
    co-observation. Different scopes are not a logical contradiction.
    No inference of packet loss, network RTT, or service-to-node binding.
    """
    context=performance_context(ledger,observable=True)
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
        if nodes and apps:
            result.append({"kind":"Conflict","goal":"explain_network_scope_and_mechanism",
                           "basis_refs":[context["source_ref"]],"window":window,
                           "retransmission_scopes":nodes,"latency_scopes":apps,
                           "scope":"co_observed_distinct_aggregates_not_logical_conflict",
                           "limits":["retransmission_not_packet_loss_rate",
                                     "application_latency_not_network_rtt",
                                     "topology_not_executed_request_path"]})
    return result


# Verified native tool channels describe *what can be requested*, not
# what a future observation will contain. Unknown registered tools are not
# asserted incapable. This table makes no claims about missing ground truth.
NETWORK_CONTEXT_CHANNELS={
    "GetResources":"inventory_and_placement",
    "DescribeResource":"object_configuration_and_status",
    "GetAppYAML":"workload_configuration",
    "GetAlerts":"captured_aggregate_alerts",
    "GetErrorLogs":"application_error_summary",
    "GetRecentLogs":"application_logs",
    "GetServiceDependencies":"static_dependency_topology",
    "CheckServiceConnectivity":"service_endpoint_reachability",
    "GetClusterConfiguration":"cluster_configuration",
    "CheckNodeServiceStatus":"node_component_status",
    "ListCodeFiles":"source_inventory",
    "GetSourceCode":"source_text",
}


def independently_grounded_comparison(ledger,app):
    """A resource contrast or explicitly typed local code effect is a
    separate acquisition reason. Generic latency/traffic/errors are not.
    Never infer a mechanism from the presence of a log or source listing.
    """
    if app in resource_comparison_goals(ledger):
        return True
    effect=effect_context(ledger,app)
    return any(e.get("effect_eligible") and e.get("compatible_code_causes")
               for e in effect["effects"])


def network_only_scopes(ledger):
    """Scopes observed in the same aggregate network-anomaly windows.

    Defer broad automatic recovery only where its sole anchor is an
    aggregate symptom within this question, not independent local evidence.
    Include all affected service rows in that window, not only latency rows.
    """
    questions=network_questions(ledger)
    if not questions:
        return set()
    windows={q["window"] for q in questions}
    return {r["target"][4:] for r in performance_context(ledger,observable=True)["rows"]
            if r["window"] in windows and r["target"].startswith("app/")
            and not independently_grounded_comparison(ledger,r["target"][4:])}


def network_observability(ledger,question,registry,remaining):
    """Separate direct discriminators from indirect comparison inputs.

    Current validated acquisition model has no network-path RTT, measured
    loss rate or executed request-path provider. Do not assert those facts
    are absent from the world, future tools, or unparsed raw observations.
    A new registry capability needs a validated contract before it can
    establish a direct measurement path. No inference of either mechanism,
    no acceptance/stop advice, no restriction on native model actions.
    """
    from native_semantic_acquisition import semantic_input_choices
    channels={tool:NETWORK_CONTEXT_CHANNELS[tool] for tool in sorted(registry)
              if tool in NETWORK_CONTEXT_CHANNELS}
    unknown=sorted(set(registry)-NETWORK_CONTEXT_CHANNELS.keys())
    placement=placement_context(ledger)
    offers=placement_offers(ledger)
    if placement["conflicting_pod_count"]:
        placement_state="conflicting_input"
    elif all(placement["app_nodes"].get(a) for a in question["latency_scopes"]):
        placement_state="observed_context_not_fault_localization"
    elif offers and semantic_input_choices([],ledger,registry,remaining,scoped_source_offers=[offers]):
        placement_state="admissible_missing_context"
    elif offers and semantic_input_choices([],ledger,registry,len(offers),scoped_source_offers=[offers]):
        placement_state="insufficient_budget"
    elif offers:
        placement_state="no_admissible_registered_context_path"
    else:
        placement_state="no_current_novel_context_path"
    direct=["path_scoped_network_delay","path_scoped_packet_loss_rate","executed_request_path"]
    return {"direct_discriminators":{k:"no_validated_acquisition_path" for k in direct},
            "context_channels":channels,"unmodeled_registered_tools":unknown,
            "placement_acquisition":placement_state,
            "mechanism_resolution":"not_identified_by_current_validated_channels",
            "scope_resolution":"placement_and_retransmission_do_not_localize_fault",
            "automatic_policy":"no_generic_channel_expansion_for_network_only_scope",
            "scope":"validated_planner_capability_not_proof_of_absence"}


def relevant_listed_sources(ledger,batches):
    """Do not automatically expand a listing-only inquiry during a network
    scope comparison without separate resource or typed local code evidence.

    Only speculative listing-triggered batches are filtered here. Keep
    independent validator paths, OOM paths and every native model action.
    Generic latency alone cannot distinguish code from network mechanisms.
    """
    if not network_questions(ledger):
        return batches
    kept=[]
    for batch in batches:
        apps={o.get("arguments",{}).get("app_name") for o in batch}
        if len(apps)!=1 or None in apps:
            kept.append(batch)
            continue
        app=next(iter(apps))
        if independently_grounded_comparison(ledger,app):
            kept.append(batch)
    return kept


def diagnostic_questions(ledger,registry=None,remaining=None):
    result=[{"kind":"Coverage","goal":"resource_supply_vs_demand",
             "target":"app/"+app,"dimension":dimension,"basis_refs":refs,
             "scope":"comparison_opportunity_not_verified_mechanism"}
            for app,dims in resource_comparison_goals(ledger).items()
            for dimension,refs in dims.items()]
    network=network_questions(ledger)
    if network:
        placement=placement_context(ledger)
        for q in network:
            q["placement"]={**placement,"app_nodes":{app:placement["app_nodes"].get(app,[]) for app in q["latency_scopes"]}}
            q["distinct_scope_comparison"]={app:("disjoint_displayed_scopes" if not set(nodes)&set(q["retransmission_scopes"]) else "overlapping_displayed_scopes")
                for app,nodes in placement["app_nodes"].items() if app in q["latency_scopes"] and nodes}
            q["placement_status"]=("conflicting_displayed_placement" if placement["conflicting_pod_count"] else
                "displayed_placement_available" if set(q["latency_scopes"])<=placement["app_nodes"].keys() else
                "missing_placement_input" if placement_offers(ledger) else "no_current_placement_offer")
            if registry is not None and remaining is not None:
                q["observability"]=network_observability(ledger,q,registry,remaining)
    for q in result:
        scope=ledger_source_scope(ledger,q["target"][4:])
        q["source_input_status"]=scope["status"]
        q["configuration_observed"]=any(e["tool"]=="GetAppYAML" and e["args"].get("app_name")==q["target"][4:] for e,_ in observed_rows(ledger))
    association=incident_questions(ledger)
    for q in association:
        attempts=[e for e in ledger.entries if e["tool"]=="GetErrorLogs" and e["args"].get("namespace")==ledger.namespace and e["args"].get("service_name")==q["entry"]]
        q["log_input_status"]=("observed_for_comparison" if any(e["status"]=="observed" and not e.get("error") for e in attempts) else
                               "attempted_unavailable" if attempts else "missing")
    entry_questions=request_entry_questions(ledger)
    for q in entry_questions:
        attempts=[e for e in ledger.entries if e["tool"]=="GetErrorLogs"
                  and e["args"].get("namespace")==ledger.namespace and e["args"].get("service_name")==q["entry"]]
        q["log_input_status"]=("observed_for_comparison" if any(e["status"]=="observed" and not e.get("error") for e in attempts)
                               else "attempted_unavailable" if attempts else "missing")
    return network+association+entry_questions+result


def diagnostic_question_prompt(ledger,registry=None,remaining=None,*,compact=False):
    questions=diagnostic_questions(ledger,registry,remaining)
    if not questions:
        return ""
    if compact:
        return "\n\n## CDEA unresolved diagnostic questions\n"+json.dumps(questions,ensure_ascii=False,sort_keys=True,separators=(",",":"))
    return ("\n\n## CDEA unresolved diagnostic questions\n"
            "Compare mechanisms and incident scopes using the referenced observations. "
            "These questions are not root causes, acceptance criteria or instructions to submit. "
            "Co-observed symptoms may have several causes. Do not infer that a missing direct "
            "measurement confirms or excludes an explanation. Investigate independently grounded "
            "contrasts when the registered tools can supply them; otherwise keep the limitation explicit. "
            "A no_validated_acquisition_path entry describes the planner capability, not evidence against a hypothesis. "
            "Do not replace a missing direct measurement with reachability, a healthy component, static topology, "
            "or timeout observations. Compare alternative locations and mechanisms on the same observation basis; "
            "neither the most conspicuous metric nor the location of the affected caller alone establishes the fault origin.\n"
            +json.dumps(questions,ensure_ascii=False,sort_keys=True,separators=(",",":")))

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
        if (e["tool"]!="GetResources" or resource_type(a)!="pods"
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


def placement_offers(ledger):
    """Acquire only the missing global placement channel(s) for an open
    aggregate scope question. Both inputs are required for a nominal join.
    A failed attempt exhausts the corresponding automatic read; no retries.
    """
    from observation_helpers import resource_type
    questions=network_questions(ledger)
    if not questions:
        return []
    placement=placement_context(ledger)
    if placement["conflicting_pod_count"]:
        return []
    missing=[flag for flag,key in (("output_wide","nodes_observed"),("show_labels","labels_observed"))
             if not placement[key]]
    if not missing:
        return []
    prior={flag for e in ledger.entries for flag in ("output_wide","show_labels")
           if e["tool"]=="GetResources" and resource_type(e["args"])=="pods"
           and e["args"].get("namespace")==ledger.namespace and not e["args"].get("name")
           and not e["args"].get("label_selector") and not e["args"].get("field_selector")
           and e["args"].get(flag) is True}
    if prior.intersection(missing):
        return []
    ref=questions[0]["basis_refs"][0]
    return [check("GetResources",{"namespace":ledger.namespace,"resource_type":"pods",flag:True},ref,
                  "The displayed Pod identity or placement channel may support a scope comparison.",
                  "A missing, conflicting or incomplete return leaves placement unverified.")
            for flag in missing]


def diagnostic_question_plan(ledger,registry,remaining,planned):
    """Choose among complete admitted diagnostic read groups, not guessed
    causal outcomes. Preserve existing typed local/competition tests and
    observed resource comparisons. Prefer a scope comparison over a
    missing association input, then lower-priority discovery.
    """
    if planned and any(c.condition_groups or c.decision_groups or c.competition_groups
                       for c in planned[1]):
        return None
    # Independently grounded resource mechanisms should not be displaced
    # merely because an unrelated aggregate network anomaly also exists.
    if planned and resource_comparison_goals(ledger) and any(
            c.role=="semantic_comparison_input" and c.tool in {"ListCodeFiles","GetSourceCode"}
            for c in planned[1]):
        return None
    ranked=rank_question_batches(question_batches(ledger,registry,remaining))
    return (ranked[0]["goal"],ranked[0]["plan"]) if ranked else None


def question_batches(ledger,registry,remaining):
    """Enumerate complete admitted acquisition groups for question families.

    Score only distinct, observation-grounded comparison opportunities.
    More candidate labels, duplicate receipts or files do not create more
    questions. A batch is not evidence that a mechanism will be resolved.
    """
    from native_semantic_acquisition import semantic_input_choices
    from cdea import advice_decision
    from dataclasses import replace
    batches=[]
    net=network_questions(ledger)
    placement=placement_offers(ledger)
    if placement:
        # A complete placement join can contextualize each distinct
        # affected application's scope, not establish the fault location.
        scopes={(q["window"],app) for q in net for app in q["latency_scopes"]}
        refs={r for q in net for r in q["basis_refs"]}|set(placement_context(ledger)["basis_refs"])
        batches.append(("network_scope_placement",[placement],scopes,True,refs))
    association=incident_questions(ledger)
    for offer in incident_log_offers(ledger):
        entry=offer["arguments"]["service_name"]
        scopes={(q["entry"],q["target"]) for q in association if q["entry"]==entry}
        refs={r for q in association if q["entry"]==entry for r in q["basis_refs"]}
        batches.append(("request_effect_association",[[offer]],scopes,False,refs))
    for offer in early_request_log_offers(ledger):
        entry=offer["arguments"]["service_name"]
        q=next(q for q in request_entry_questions(ledger) if q["entry"]==entry)
        # The unit is the affected entry, not the number of repeated
        # alert rows or request occurrences. Never count unknown targets.
        batches.append(("request_entry_error_context",[[offer]],{(entry,)},2,set(q["basis_refs"])))
    result=[]
    for goal,offers,scopes,scope_question,refs in batches:
        plan=semantic_input_choices([],ledger,registry,remaining,scoped_source_offers=offers)
        if plan is None or not scopes:
            continue
        # The independently admitted wire stays unchanged; retain every
        # validated observation supporting the comparison objective.
        plan=(plan[0],[replace(c,evidence_refs=tuple(sorted(set(c.evidence_refs)|refs))) for c in plan[1]],
              sorted(set(plan[2])|refs))
        # Reuse the native planner to verify a feasible first action from
        # this exact complete batch. No reads are executed by enumeration.
        decision=advice_decision(plan[0],plan[1],remaining,"cdea")
        if decision["selected"] is None:
            continue
        count=len(scopes)
        cost=len(plan[1])
        result.append({"goal":goal,"plan":plan,
            "scope_question_count":count if scope_question==True else 0,
            "comparison_opportunity_count":count,
            "nominal_reads":cost,
            "signature":tuple(sorted(c.signature for c in plan[1])),
            "rank":(int(scope_question),count,-cost)})
    return result


def rank_question_batches(batches):
    """Lexicographic structural priority, not estimated information gain.

    Prefer a directly observed failed request entry before a scope-only
    comparison and a missing local association channel. Within a class prefer distinct comparisons,
    then fewer reads. Ties are deterministic. Native typed obligations
    and independently grounded resource paths remain outside this pool.
    """
    return sorted(batches,key=lambda b:(tuple(-n for n in b["rank"]),b["signature"]))
