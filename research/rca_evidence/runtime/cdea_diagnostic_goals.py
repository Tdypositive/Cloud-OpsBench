"""Observation-grounded diagnostic questions for CDEA only.

A question is an unresolved comparison, not a candidate verdict, a
probability, or a stopping rule. Never read metadata, labels or future
observations. A listed file is a feasible input, not evidence of relevance.
"""
import json
from asrs_scheduling import observed_rows, check, same_read
from asrs_performance import performance_context
from cdea_observation_goals import resource_comparison_goals
from code_semantic_review import effect_context
from incident_path_witness import request_rows, witnesses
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


def relevant_listed_sources(ledger,batches):
    """Do not automatically expand a listing-only inquiry during a network
    scope comparison without separate resource or typed local code evidence.

    Only speculative listing-triggered batches are filtered here. Keep
    independent validator paths, OOM paths and every native model action.
    Generic latency alone cannot distinguish code from network mechanisms.
    """
    if not network_questions(ledger):
        return batches
    resource=resource_comparison_goals(ledger)
    kept=[]
    for batch in batches:
        apps={o.get("arguments",{}).get("app_name") for o in batch}
        if len(apps)!=1 or None in apps:
            kept.append(batch)
            continue
        app=next(iter(apps))
        effect=effect_context(ledger,app)
        typed=any(e.get("effect_eligible") and e.get("compatible_code_causes")
                  for e in effect["effects"])
        if app in resource or typed:
            kept.append(batch)
    return kept


def diagnostic_questions(ledger):
    result=[{"kind":"Coverage","goal":"resource_supply_vs_demand",
             "target":"app/"+app,"dimension":dimension,"basis_refs":refs,
             "scope":"comparison_opportunity_not_verified_mechanism"}
            for app,dims in resource_comparison_goals(ledger).items()
            for dimension,refs in dims.items()]
    return network_questions(ledger)+incident_questions(ledger)+result


def diagnostic_question_prompt(ledger):
    questions=diagnostic_questions(ledger)
    if not questions:
        return ""
    return ("\n\n## CDEA unresolved diagnostic questions\n"
            "Compare mechanisms and incident scopes using the referenced observations. "
            "These questions are not root causes, acceptance criteria or instructions to submit. "
            "Co-observed symptoms may have several causes. Do not infer that a missing direct "
            "measurement confirms or excludes an explanation. Investigate independently grounded "
            "contrasts when the registered tools can supply them; otherwise keep the limitation explicit.\n"
            +json.dumps(questions,ensure_ascii=False,sort_keys=True,separators=(",",":")))
