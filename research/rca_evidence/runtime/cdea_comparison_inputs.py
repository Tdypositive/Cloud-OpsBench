"""Bounded CDEA cross-channel comparison inputs from actual scoped receipts.

Reuse existing strict parsers. A configuration is not a measured resource
usage; topology is not a request trace; a log is not time-aligned to alerts.
No cause ranking, negative inference, acceptance or additional tool call.
"""
import json


MAX_APPS=8
MAX_INPUTS=8
MAX_CONTAINERS=16


def resource_configuration(raw,namespace,app):
    from evidence_ledger import deployment_manifest
    from asrs_scheduling import quantity
    spec=deployment_manifest(raw,namespace,app)
    template=(spec or {}).get("template")
    pod=template.get("spec") if isinstance(template,dict) else None
    containers=pod.get("containers") if isinstance(pod,dict) else None
    if not isinstance(containers,list) or not 0<len(containers)<=MAX_CONTAINERS:
        return []
    result=[]
    for i,container in enumerate(containers):
        if not isinstance(container,dict):
            continue
        resources=container.get("resources")
        if not isinstance(resources,dict):
            continue
        row={"container_index":i}
        for group in ("requests","limits"):
            values=resources.get(group)
            if not isinstance(values,dict):
                continue
            for resource,unit in (("cpu","cores"),("memory","bytes")):
                v=values.get(resource)
                if type(v) not in (str,int,float) or len(str(v))>64:
                    continue
                parsed=quantity(str(v),resource)
                if parsed is not None and parsed>0:
                    row[group+"_"+resource+"_"+unit]=str(parsed)
        if len(row)>1:
            result.append(row)
    return result


def comparison_inputs(ledger):
    from asrs_scheduling import observed_rows
    from asrs_code_defect import app_binding
    from asrs_performance import performance_context
    from performance_code_scope import listed_paths
    from performance_semantic_review import observed_context
    rows={e["step"]:(e,raw) for e,raw in observed_rows(ledger) if not e.get("error")}
    from cdea_observation_goals import resource_comparison_goals
    resource_goals=resource_comparison_goals(ledger)
    context=performance_context(ledger,observable=True)
    apps={r["target"][4:] for r in context["rows"] if r["target"].startswith("app/")}
    apps.update(resource_goals)
    apps.update(e["args"]["app_name"] for e,raw in rows.values()
                if e["tool"]=="ListCodeFiles" and listed_paths(raw,e["args"].get("app_name")))
    result=[]
    for app in sorted(apps)[:MAX_APPS]:
        binding,_=app_binding(ledger,app)
        if binding.verdict!="supported" or not binding.positive<=rows.keys():
            continue
        optional=observed_context(rows,app,ledger.namespace)
        # The shared optional parser's CPU-only projection is superseded
        # here by per-container displayed CPU and memory requests/limits.
        inputs=[item for item in optional["observations"] if item["source"]!="GetAppYAML"]
        manifests=[(ref,raw) for ref,(e,raw) in rows.items()
                   if e["tool"]=="GetAppYAML" and e["args"]=={"app_name":app}]
        if manifests and len({raw for _,raw in manifests})==1:
            ref,raw=manifests[-1]
            config=resource_configuration(raw,ledger.namespace,app)
            if config:
                inputs.append({"ref":ref,"source":"GetAppYAML","containers":config,
                              "scope":"displayed_deployment_template_not_runtime_usage"})
        inputs.sort(key=lambda item:(item["source"],item["ref"]))
        if inputs or optional["conflicting_requests_withheld"]:
            result.append({"app":app,"binding_refs":sorted(binding.positive),
                "observed_resource_dimensions":resource_goals.get(app,{}),
                "inputs":inputs[:MAX_INPUTS],
                "omitted_inputs":max(0,len(inputs)-MAX_INPUTS)+optional["additional_observations_omitted"],
                "conflicting_requests_withheld":optional["conflicting_requests_withheld"]})
    if not result:
        return None
    return {"scope":"scoped_observed_comparison_inputs_not_causal_proof",
            "applications":result,"unexamined_apps":max(0,len(apps)-MAX_APPS)}


def comparison_inputs_prompt(ledger,*,compact=False):
    data=comparison_inputs(ledger)
    if data is None:
        return ""
    if compact:
        return "\n\n## CDEA scoped cross-channel inputs\n"+json.dumps(data,ensure_ascii=False,separators=(",",":"))
    return ("\n\n## CDEA scoped cross-channel inputs\n"
            "Compare the actual observed configuration, source operations, logs and "
            "aggregate signals for the same application. Configuration values are not "
            "runtime usage; log and topology observations do not establish causal timing "
            "or an affected request path. A missing value or withheld conflict is not "
            "negative evidence. Consult the original receipt for details.\n"
            +json.dumps(data,ensure_ascii=False,separators=(",",":")))
