"""Discover finite node-operation tests from scoped observed Pod effects.

This produces read opportunities only; no candidate finding or certificate
is mutated. Each next action requires the actual preceding observation.
"""
import re
from cdea_actions import Check, select_check, validated_arguments
from observation_helpers import RESOURCE_NAME, resource_type, action_key
from asrs_scheduling import observed_rows, descriptions, same_read
from asrs_component_effect import COMPONENT_CAUSES, pod_effect, node_ready, listed_pods
from asrs_workload import top_field


def component_discovery(ledger, registry, remaining):
    if remaining<=0:
        return []
    rows=observed_rows(ledger)
    prior=set()
    for e in ledger.entries:
        args=validated_arguments(e["tool"],e["args"],registry,ledger.namespace)
        if args is not None:
            prior.add(action_key(e["tool"],args))
    results={}
    pods={e["args"].get("name") for e,_ in rows if e["tool"]=="DescribeResource"
          and resource_type(e["args"])=="pods" and e["args"].get("namespace")==ledger.namespace}
    for pod in sorted(p for p in pods if isinstance(p,str) and re.fullmatch(RESOURCE_NAME,p)):
        pref,raw=same_read(descriptions(rows,ledger.namespace,"pods",pod))
        if raw is None:
            continue
        node=(top_field(raw,"Node") or "").split("/",1)[0]
        if not re.fullmatch(RESOURCE_NAME,node):
            continue
        nref,nraw=same_read(descriptions(rows,ledger.namespace,"nodes",node))
        for service in sorted(COMPONENT_CAUSES.values()):
            if not pod_effect(raw,service,ledger.namespace,pod,node):
                continue
            status_args={"node_name":node,"service_name":service}
            if action_key("CheckNodeServiceStatus",status_args) in prior:
                continue
            if nraw is None:
                tool="DescribeResource"
                offer={"tool":tool,"arguments":{"resource_type":"nodes","name":node},
                       "basis":pref,"supports":"The assigned node reports a matching functional failure.",
                       "challenges":"The node does not corroborate the observed Pod effect."}
                _,allowed=select_check([offer],ledger,registry)
                if not allowed:
                    continue
                args=validated_arguments(tool,offer["arguments"],registry,ledger.namespace)
                refs={pref}
            else:
                # Require the exact named node and independent matching
                # effect before admitting the fixed catalogue service.
                if top_field(nraw,"Name")!=node or not node_ready(nraw,service) or pod not in listed_pods(nraw,ledger.namespace):
                    continue
                tool="CheckNodeServiceStatus"
                args=validated_arguments(tool,status_args,registry,ledger.namespace)
                refs={pref,nref}
            if args is None or action_key(tool,args) in prior:
                continue
            check=Check("component_discovery",tool,args)
            if check.signature not in results:
                results[check.signature]=(check,set())
            results[check.signature][1].update(refs)
    return [results[k] for k in sorted(results)]
