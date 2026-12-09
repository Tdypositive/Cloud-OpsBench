"""ASRS-only model-directed continuation, without acquisition ranking.

Hold an insufficient draft when there is an independently admitted fresh
test of a missing local condition or of the displayed semantic scope.
Do not dispatch, rank or recommend tools. An unchanged observation set
cannot earn another hold, even if the model changes the draft wording.
"""
from observation_helpers import action_key


def evidence_version(ledger):
    return frozenset((action_key(e["tool"],e["args"]),e["observation_sha256"])
                     for e in ledger.entries if e["status"]=="observed" and not e.get("error"))


def semantic_recovery_checks(ledger,candidate,info,review):
    """Unused scoped context that can change a CPU comparison packet.

    Do not retry the same review, add speculative tools, or credit a failed
    observation. Existing performance packet preparation and ordinary
    admission remain authoritative. Static topology/positive logs/template
    context do not independently establish mechanism or time alignment.
    """
    if (info.get("validator")!="snapshot_performance_context"
            or not candidate.identity.startswith("pod_cpu_overload@app/")
            or not isinstance(review,dict)
            or review.get("status")!="structurally_valid_semantic_assessment"
            or review.get("comparative_verdict")!="undetermined"
            or candidate.conditions["B"]!="supported"
            or any(v in {"conflict","refuted"} for v in candidate.conditions.values())):
        return []
    from performance_semantic_review import prepare_packet
    from asrs_scheduling import check
    packet=prepare_packet(ledger,candidate,info)["packet"]
    if packet is None or review.get("packet_id")!=packet["packet_id"]:
        return []
    context=packet["optional_context"]
    if context["conflicting_requests_withheld"] or context["additional_observations_omitted"]:
        return []
    app=packet["app"]
    options=[("GetAppYAML",{"app_name":app}),("GetServiceDependencies",{"service_name":app})]
    if ledger.namespace:
        options.extend((tool,{"namespace":ledger.namespace,"service_name":app})
                       for tool in ("GetErrorLogs","GetRecentLogs"))
    attempted={action_key(e["tool"],e["args"]) for e in ledger.entries}
    return [check(tool,args,packet["signal"]["ref"],
                  "Fresh scoped comparator context may distinguish resource pressure, code or downstream mechanisms.",
                  "An empty or inconclusive return cannot exclude a competing mechanism.")
            for tool,args in options if action_key(tool,args) not in attempted]


def reachability(evaluated,proposed,ledger,registry,gate,*,remaining_tools):
    """Inspect admitted whole batches without ranking or dispatching a tool.

    A reachable input is not a promise of a successful result or resolution.
    No validated native path means a validator limitation, not proof that the
    benchmark can never expose the mechanism. Keep local and semantic tests
    separate and do not expose action identities in ASRS-only feedback.
    """
    from advisor_plan import admit_read_batch
    lead=next(((c,i) for c,i in evaluated if c.identity==proposed),None)
    if lead is None:
        return {"state":"candidate_not_evaluated","minimum_tools":None,"groups":[]}
    candidate,info=lead
    unknown=[k for k in "BML" if candidate.conditions[k]=="unknown"]
    groups=[]
    def examine(kind,offers,together=False):
        if not offers:
            return
        admitted,rejected=admit_read_batch(offers,ledger,registry)
        count=len(admitted)
        minimum=(count if together else 1) if count and (not together or not rejected) else None
        state=("no_admitted_complete_batch" if minimum is None else
               "budget_blocked" if minimum>remaining_tools else "reachable")
        groups.append({"kind":kind,"state":state,"minimum_tools":minimum,
                       "offered":len(offers),"admitted":count})
    def local(detail,kind):
        if "advisor_read_alternatives" in detail:
            for batch in detail["advisor_read_alternatives"]:
                examine(kind,batch,True)
        elif detail.get("advisor_read_batch"):
            examine(kind,detail["advisor_read_batch"],True)
        elif detail.get("next_checks"):
            examine(kind,detail["next_checks"],bool(detail.get("all_next_checks_required")))
        else:
            examine(kind,detail.get("graded_binding_next_checks") or [])
    if unknown:
        local(info,"local_condition")
        examine("semantic_input",info.get("semantic_source_checks") or [],True)
        examine("semantic_discrimination_context",info.get("semantic_recovery_checks") or [])
    # A rejected mechanism may still have a fresh, same-app alternative
    # investigation. This is deliberately not a new causal certificate.
    cause,sep,app=proposed.partition("@app/")
    alternatives=[]
    if sep and cause=="container_memory_limit_too_low":
        from asrs_code_defect import oom_source_inquiries
        for offers in oom_source_inquiries(ledger,app):
            examine("oom_code_comparison_input",offers,True)
    if sep and cause=="pod_network_delay":
        for rival,detail in evaluated:
            signal=detail.get("mechanism_indication") or {}
            if (rival.identity!="pod_cpu_overload@app/"+app
                    or rival.conditions["B"]!="supported"
                    or any(v in {"conflict","refuted"} for v in rival.conditions.values())
                    or not signal.get("latency_increases")):
                continue
            if detail.get("semantic_review_readiness",{}).get("status")=="ready_for_semantic_review":
                groups.append({"kind":"same_app_cpu_reconsideration","state":"reachable",
                               "minimum_tools":0,"offered":0,"admitted":0})
                alternatives.append({"family":"resource_pressure","signal_refs":signal["refs"],
                                     "scope":"observed_aggregate_not_causal_proof"})
            else:
                examine("same_app_cpu_comparison_input",detail.get("semantic_source_checks") or [],True)
    blockers=set(gate.get("material_rivals") or [])
    blockers.update((gate.get("observable_competition") or {}).get("pending_discriminative_reads") or [])
    for rival,detail in evaluated:
        if rival.identity in blockers and rival.identity!=proposed:
            local(detail,"material_competition")
    feasible=[g["minimum_tools"] for g in groups if g["state"]=="reachable"]
    limits={k:v for k,v in (info.get("native_condition_limits") or {}).items() if k in unknown}
    state=("reachable" if feasible else
           "budget_blocked" if any(g["state"]=="budget_blocked" for g in groups) else
           "no_admitted_complete_batch" if groups else
           "declared_native_path_limit" if limits else "no_current_validated_offer")
    return {"state":state,"minimum_tools":min(feasible) if feasible else None,
            "groups":groups,"unresolved_local_conditions":unknown,
            "native_condition_limits":limits,"material_competition_pending":bool(blockers),
            "scope":"current_admitted_batches_not_causal_sufficiency",
            **({"observed_alternative_indications":alternatives} if alternatives else {})}


def continuation(evaluated,proposed,ledger,registry,gate,*,remaining_tools,
                 remaining_models,previous_version):
    if (remaining_tools<0 or remaining_models<3 or gate.get("decision")!="abstain"
            or gate.get("terminal_status") not in {"stalled","provisionally_resolved"}):
        return None
    version=evidence_version(ledger)
    if version==previous_version:
        return None
    lead=next(((c,i) for c,i in evaluated if c.identity==proposed),None)
    if lead is None:
        return None
    candidate,info=lead
    if any(v in {"conflict","refuted"} for v in candidate.conditions.values()) or gate.get("conflicting_candidates"):
        return None
    report=reachability(evaluated,proposed,ledger,registry,gate,remaining_tools=remaining_tools)
    if report["state"]!="reachable":
        return None
    # Evidence obligations, not CDEA tool selection or ranking.
    obligations=[]
    if candidate.conditions["B"]=="unknown":
        obligations.append({"condition":"B","goal":"Verify the proposed object's exact identity and scope using an independently bound observation; a candidate name or source listing alone is not binding."})
    if info.get("validator")=="snapshot_code_defect_context":
        scope=info.get("code_source_scope") or {}
        if scope.get("status")!="all_listed_sources_observed":
            obligations.append({"condition":"semantic_input","goal":"Complete the independently displayed source scope for the proposed application. Source inspection is comparison input, not proof of deployed execution.",
                                "scope_status":scope.get("status"),"listed_files":scope.get("listed_count"),
                                "observed_files":scope.get("observed_count"),"listing_receipts":scope.get("listing_refs") or []})
        if info.get("code_effect_context_status")=="no_positive_scoped_effect":
            obligations.append({"condition":"semantic_input","goal":"Obtain a positive same-application runtime anomaly that can be compared with the proposed code mechanism. Empty or unavailable logs do not disprove the defect."})
    elif info.get("semantic_source_checks"):
        obligations.append({"condition":"semantic_input","goal":"Complete the displayed source scope needed to compare the proposed mechanism with code alternatives."})
    if any(g["kind"]=="semantic_discrimination_context" and g["state"]=="reachable" for g in report["groups"]):
        obligations.append({"condition":"semantic_discrimination","goal":"The CPU/source comparison is undetermined. Obtain fresh scoped positive log, dependency or resource-configuration context that may distinguish resource pressure from code-driven or downstream mechanisms. Missing context and static topology alone do not refute alternatives."})
    if any(g["kind"]=="oom_code_comparison_input" and g["state"]=="reachable" for g in report["groups"]):
        obligations.append({"condition":"competition","goal":"A scoped container OOM observation does not distinguish a low memory limit from abnormal application demand. Investigate the displayed source and compare both explanations; do not infer either cause from OOM alone."})
    if any(g["kind"] in {"same_app_cpu_reconsideration","same_app_cpu_comparison_input"} and g["state"]=="reachable" for g in report["groups"]):
        obligations.append({"condition":"competition","goal":"The same application has observed CPU throttling, increased CPU use and latency. Reconsider resource pressure, code demand and network delay using the current receipts and any missing comparison inputs. Co-observation is not proof of the replacement cause."})
    if report["material_competition_pending"]:
        obligations.append({"condition":"competition","goal":"Discriminate the remaining material competing explanations using actual scoped evidence."})
    return version,{"reason":"Evidence is not yet sufficient to stop. A fresh scoped investigation is available. Use the original tools and observations to resolve the stated evidence obligations, then submit a fresh diagnosis. Do not repeat unchanged reads or treat missing data as refutation.",
                    "proposed_object":proposed.partition("@")[2],"evidence_obligations":obligations,
                    "unresolved_local_conditions":report["unresolved_local_conditions"],
                    "material_competition_pending":report["material_competition_pending"],
                    "displayed_source_scope_incomplete":bool(info.get("semantic_source_checks")),
                    "reachability":report,
                    "condition_meanings":{"B":"object binding","M":"local failure mechanism","L":"observed effect linkage"},
                    "scope":"model_directed_investigation_not_tool_selection"}
