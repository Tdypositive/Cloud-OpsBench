"""Admit displayed-source acquisition as CDEA evidence, not ASRS review.

The planner's native causal tests retain priority. When they are absent,
a complete currently admissible semantic-input batch is preferable to
speculative workload discovery. No assessment, M/L/X promotion, or stop
decision is performed here. No unobserved source path may be guessed.
"""
from dataclasses import replace
import re
from advisor_plan import admit_read_batch


def semantic_input_choices(evaluated,ledger,registry,remaining,*,scoped_source_offers=()):
    pool={}
    refs=set()
    batches=list(scoped_source_offers)
    for candidate,info in evaluated:
        if (candidate.scope!="snapshot" or candidate.conditions["B"]!="supported"
                or any(v in {"refuted","conflict"} for v in candidate.conditions.values())):
            continue
        offers=info.get("semantic_source_checks") or []
        if offers:
            batches.append(offers)
    for offers in batches:
        current,rejected=admit_read_batch(offers,ledger,registry)
        if rejected or not current:
            continue
        group=frozenset(current)
        for key,(check,basis) in current.items():
            existing=pool.get(key)
            groups=set(existing.read_groups) if existing else set()
            groups.add((group,group))
            anchors=set(existing.evidence_refs) if existing else set()
            anchors.update(basis)
            pool[key]=replace(check,role="semantic_comparison_input",
                read_groups=tuple(sorted(groups,key=lambda g:(sorted(g[0]),sorted(g[1])))),
                evidence_refs=tuple(sorted(anchors)))
            refs.update(anchors)
    if not pool:
        return None
    return ("Acquire displayed source for a bounded mechanism comparison; "
            "source coverage does not establish causal attribution.",
            [pool[k] for k in sorted(pool)],sorted(refs))


def prefer_semantic_inputs(planned,evaluated,ledger,registry,remaining,*,scoped_source_offers=()):
    if planned and any(c.condition_groups or c.decision_groups or c.competition_groups
                       for c in planned[1]):
        return planned
    return semantic_input_choices(evaluated,ledger,registry,remaining,scoped_source_offers=scoped_source_offers) or planned


# A compact receipt index, not a second diagnosis or a semantic assessment.
# Limit only the derived index; every raw observation remains in the prompt.
MAX_INDEX_APPS=8
MAX_INDEX_EFFECTS=8


def evidence_index(ledger):
    """Describe the actual observed source inventory and typed effect inputs.

    Restrict to applications with a valid, previously observed source listing.
    Preserve identity, conflict and incomplete coverage states. Never infer a
    cause from a metric, infer absence from missing effects, or rank candidates.
    """
    from asrs_scheduling import observed_rows
    from asrs_code_defect import app_binding
    from performance_code_scope import listed_paths,ledger_source_scope
    from code_semantic_review import effect_context
    apps=sorted({e["args"].get("app_name") for e,raw in observed_rows(ledger)
                 if e["tool"]=="ListCodeFiles" and listed_paths(raw,e["args"].get("app_name"))})
    if not apps:
        return None
    rows=[]
    for app in apps[:MAX_INDEX_APPS]:
        scope=ledger_source_scope(ledger,app)
        binding,_=app_binding(ledger,app)
        effect=effect_context(ledger,app)
        effects=[]
        eligible=[e for e in effect["effects"] if e["effect_eligible"]]
        # Prefer typed dimensions over nonspecific positive effect context;
        # this is ordering of evidence, never of diagnostic hypotheses.
        eligible.sort(key=lambda e:("compatible_code_causes" not in e,"effect_kind" not in e,e["ref"]))
        for e in eligible[:MAX_INDEX_EFFECTS]:
            item={"ref":e["ref"],"tool":e["source"]}
            if "compatible_code_causes" in e:
                item["compatible_code_causes"]=e["compatible_code_causes"]
                item["scope"]="typed_effect_compatibility_not_cause_proof"
            elif e.get("effect_kind"):
                item["kind"]=e["effect_kind"]
                item["scope"]=e.get("scope","scoped_abnormal_effect")
            else:
                item["scope"]="nonspecific_scoped_abnormal_effect"
            effects.append(item)
        rows.append({"app":app,"object_binding":binding.verdict.value if hasattr(binding.verdict,"value") else binding.verdict,
                     "source_status":scope["status"],"listed_files":scope["listed_count"],
                     "observed_files":scope["observed_count"],"listing_refs":scope["listing_refs"],
                     "source_refs":scope["source_refs"],"effect_status":effect["status"],
                     "positive_effects":effects,"additional_effects_not_indexed":len(eligible)-len(effects)})
    return {"scope":"observed_receipt_index_not_diagnosis_or_stop_decision",
            "applications":rows,"additional_apps_not_indexed":len(apps)-len(rows)}


MAX_SIGNAL_ROWS=8
RETRANSMISSION = re.compile(r"NETWORK_QUALITY_DEGRADED \[TCP Retransmission\] \| Normal=([0-9]{1,12}(?:\.[0-9]{1,12})?)retrans -> Current=([0-9]{1,12}(?:\.[0-9]{1,12})?)retrans(?: \([^()]*\))?")


def alert_comparison_context(ledger):
    """Attach comparisons only to intact, unambiguous alert rows."""
    from collections import Counter
    from asrs_performance import performance_context
    from observation_helpers import decode_log

    context=performance_context(ledger,observable=True)
    rows=[dict(row) for row in context["rows"]]
    if context["status"]=="observed_aggregate" and not context["source_conflicts"]:
        identities=Counter((row["target"],row["window"]) for row in rows)
        data=decode_log(ledger.raw(context["source_ref"]))
        for row,source in zip(rows,data["alerts"],strict=True):
            if identities[(row["target"],row["window"])]!=1:
                continue
            if "cpu_signal" in row:
                row["baseline_comparison"]="validated_aggregate_baseline_current"
            if row["target"].startswith("app/"):
                from cdea_latency_contrast import service_latency
                latency = service_latency(source)
                if latency:
                    row["service_latency"] = latency
                    row["baseline_comparison"] = "validated_aggregate_baseline_current"
            if not row["target"].startswith("node/"):
                continue
            lines=[line for line in source["evidence"]
                   if line.startswith("NETWORK_QUALITY_DEGRADED [TCP Retransmission]")]
            if len(lines)==1 and (match:=RETRANSMISSION.fullmatch(lines[0])):
                row["retransmission"]=dict(normal=match[1],current=match[2],unit="retrans")
                row["baseline_comparison"]="validated_aggregate_baseline_current"
    return dict(context,rows=rows)


def observed_signal_index(ledger):
    """Project validated aggregate observations, independently of hypotheses.

    No candidate generation, ranking, causal promotion or stopping logic.
    Retain row scope and window, original receipt reference and observation
    limitations. Unclassified rows remain unclassified; absent categories
    are not negatives. Do not combine rows or infer cross-source alignment.
    """
    context=alert_comparison_context(ledger)
    observed={e["step"]: e for e in ledger.entries
              if e.get("status")=="observed" and not e.get("error")
              and e.get("tool")=="GetAlerts" and not e.get("args")}
    conflicts=sorted(set(context.get("source_conflicts",())) & observed.keys())
    if conflicts:
        return {"scope":"aggregate_observations_not_causal_proof",
                "status":"conflicting_observations","baseline_comparison":"unknown",
                "conflict_refs":conflicts[:MAX_SIGNAL_ROWS],
                "additional_conflict_refs":max(0,len(conflicts)-MAX_SIGNAL_ROWS),
                "rows":[],"additional_rows":0}
    ref=context.get("source_ref")
    if ref not in observed or not context["rows"]:
        return None
    rows=[]
    projected_retransmission=0
    omitted_retransmission=0
    for row in context["rows"]:
        item={k:row[k] for k in ("target","window","timezone","categories")}
        item["ref"]=ref
        # Values come from the existing strict metric parser. A quantitative
        # indication is not a validated local mechanism or its causal effect.
        if "cpu_signal" in row:
            item["baseline_comparison"]=row.get("baseline_comparison","unknown")
            if "baseline_comparison" in row or "scoped_alert_limits" in row:
                item["quantitative_observation"]=row["cpu_signal"]
        if "tcp_retransmission" in row["categories"]:
            if "retransmission" not in row:
                item.setdefault("baseline_comparison","unknown")
            elif projected_retransmission<MAX_SIGNAL_ROWS:
                item["tcp_retransmission_not_loss_rate"]=row["retransmission"]
                item["baseline_comparison"]=row["baseline_comparison"]
                projected_retransmission+=1
            else:
                omitted_retransmission+=1
        if "scoped_alert_limits" in row:
            item["scoped_alert_limits"]=row["scoped_alert_limits"]
        rows.append(item)
    index={"scope":"aggregate_observations_not_causal_proof",
           "status":context["status"],"rows":rows,
           "additional_rows":max(0,len(context["rows"])-len(rows))}
    if omitted_retransmission:
        index["additional_retransmission_comparisons_not_indexed"]=omitted_retransmission
    return index


def observed_signal_prompt(ledger,*,compact=False):
    import json
    index=observed_signal_index(ledger)
    if index is None:
        return ""
    if compact:
        return "\n\n## CDEA observed signal comparison inputs\n"+json.dumps(index,ensure_ascii=False,separators=(",",":"))
    return ("\n\n## CDEA observed signal comparison inputs\n"
            "These are measured alert features from the referenced original observation, "
            "not verified causes or candidate rankings. Compare their measured direction, "
            "scope and window with the proposed generating mechanisms and the actual source, "
            "configuration or log evidence. A shared abnormal effect is not a discriminator. "
            "A metric category is not a causal explanation; omitted categories are not negative evidence. "
            "Traffic volume/rate decline is not measured packet loss. TCP retransmission is not a direct packet-loss "
            "or network-delay measurement. Application latency is not network round-trip time. "
            "Inspect incident scope and competing mechanisms before inferring a fault type or object. "
            "Do not infer a deployed execution path, cross-source time alignment or per-object "
            "measurement from aggregate values. Baseline/current in one alert row is not a time series, "
            "observed onset, a configuration change or recovery. The alert window timezone is unspecified. "
            "Preserve uncertainty where the observations "
            "cannot distinguish explanations. Use the original action/output protocol.\n"
            +json.dumps(index,ensure_ascii=False,separators=(",",":")))


def evidence_index_prompt(ledger,*,compact=False):
    import json
    index=evidence_index(ledger)
    signal_prompt=observed_signal_prompt(ledger,compact=compact)
    if index is None:
        return signal_prompt
    if compact:
        return signal_prompt+"\n\n## CDEA evidence receipt index\n"+json.dumps(index,ensure_ascii=False,sort_keys=True,separators=(",",":"))
    return (signal_prompt+"\n\n## CDEA evidence receipt index\n"
            "This is a deterministic index of the observations already acquired, not a proposed root cause. "
            "Positive effects refer to complete original receipts in the history or automatic observations. "
            "For mechanism comparison, inspect actual source operations and their execution conditions and "
            "match the abnormal effect dimension, rather than treating an ordinary loop, sleep, read or write as a defect. "
            "Typed effect compatibility is local and not causal proof or exclusion of other causes. "
            "Nonspecific effects, including container OOM, do not identify a mechanism. "
            "Incomplete, absent or conflicting inputs do not refute a hypothesis. "
            "Use the original observations and normal diagnostic protocol; do not reread merely to inspect them.\n"
            +json.dumps(index,ensure_ascii=False,sort_keys=True))


def scoped_effect_inquiries(ledger):
    """One fresh effect or dependency channel for bound source investigations.

    A container termination is a real abnormal effect but alone does not
    discriminate memory-demand mechanisms from resource configuration.
    Only complete displayed-source coverage with independently bound
    identity and OOM-only eligible context justifies this extra input.
    No candidate, causal finding, or requirement to stop is produced.
    """
    from asrs_scheduling import observed_rows,check
    from asrs_code_defect import app_binding
    from performance_code_scope import listed_paths,ledger_source_scope
    from code_semantic_review import effect_context
    # Request failure and completed source inspection can justify a missing
    # topology input independently of any ASRS candidate or stopping rule.
    from incident_dependency_inputs import incident_dependency_inquiries
    dependency_offers=incident_dependency_inquiries(ledger)
    if dependency_offers:
        return [[offer] for offer in dependency_offers]
    # A native alert snapshot is global; one attempt covers this input
    # channel. Do not retry an unavailable, empty or failed response.
    if any(e["tool"]=="GetAlerts" for e in ledger.entries):
        return []
    apps=sorted({e["args"].get("app_name") for e,raw in observed_rows(ledger)
                 if e["tool"]=="ListCodeFiles" and listed_paths(raw,e["args"].get("app_name"))})
    batches=[]
    for app in apps:
        binding,_=app_binding(ledger,app)
        if binding.verdict!="supported":
            continue
        if ledger_source_scope(ledger,app)["status"]!="all_listed_sources_observed":
            continue
        effect=effect_context(ledger,app)
        positive=[e for e in effect["effects"] if e["effect_eligible"]]
        if (effect["status"]!="positive_scoped_effect" or not positive
                or any(e.get("effect_kind")!="scoped_container_oom" for e in positive)):
            continue
        # The original Pod receipt anchors the missing effect channel.
        # The subsequent local effect parser still checks app scope.
        batches.append([check("GetAlerts",{},min(e["ref"] for e in positive),
            "A captured service metric anomaly may provide additional context for comparing the observed source and termination.",
            "The alert snapshot may provide no additional scoped effect; the mechanism remains unresolved.")])
    return batches


def early_effect_input(planned,ledger,registry,remaining):
    """Optional reordering of the existing independent effect inquiry.

    Require a single scoped, complete and admitted source investigation
    with a positive but nonspecific OOM effect. No alert prerequisite is imposed
    on other investigations, and a failed alert does not block source reads.
    No candidate labels, annotated milestones or causal promotion.
    """
    if not planned or any(e["tool"]=="GetAlerts" for e in ledger.entries):
        return None
    checks=planned[1]
    if not checks or any(c.role!="semantic_comparison_input"
                         or c.tool not in {"ListCodeFiles","GetSourceCode"}
                         or c.condition_groups or c.decision_groups or c.competition_groups
                         for c in checks):
        return None
    apps={c.arguments.get("app_name") for c in checks}
    if len(apps)!=1 or not all(isinstance(a,str) and a for a in apps):
        return None
    app=next(iter(apps))
    available={c.signature for c in checks}
    goals={goal for c in checks for _,goal in c.read_groups if goal and goal<=available}
    if not goals:
        return None
    from asrs_code_defect import app_binding,oom_source_inquiries
    from code_semantic_review import effect_context
    if app_binding(ledger,app)[0].verdict!="supported" or not oom_source_inquiries(ledger,app):
        return None
    effect=effect_context(ledger,app)
    positive=[e for e in effect["effects"] if e["effect_eligible"]]
    if (effect["status"]!="positive_scoped_effect" or not positive
            or any(e.get("effect_kind")!="scoped_container_oom" for e in positive)):
        return None
    from asrs_scheduling import check
    offers=[[check("GetAlerts",{},min(e["ref"] for e in positive),
        "An independent metric anomaly may contextualize the bound termination before inspecting source.",
        "An unavailable or inconclusive snapshot does not block source investigation or refute a mechanism.")]]
    return semantic_input_choices([],ledger,registry,remaining,scoped_source_offers=offers)


def resume_bound_source(planned,ledger,registry,remaining,app):
    """Revalidate a previously admitted scoped source investigation.

    After one independent context read, do not let unrelated identity-only
    discovery interrupt an already independently bound source batch.
    Actual local mechanism/link tests and material competition keep priority.
    Never reuse stale offers: reconstruct the current complete source batch.
    """
    if not isinstance(app,str) or not app:
        return None
    if planned and any(c.decision_groups or c.competition_groups
                       or any(k!="B" for _,_,k in c.condition_groups)
                       for c in planned[1]):
        return None
    from asrs_code_defect import app_binding,oom_source_inquiries
    if app_binding(ledger,app)[0].verdict!="supported":
        return None
    return semantic_input_choices([],ledger,registry,remaining,
        scoped_source_offers=oom_source_inquiries(ledger,app))
