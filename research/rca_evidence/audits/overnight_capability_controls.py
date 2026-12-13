"""Positive and counterfactual observation controls, never a model or label read."""
from copy import deepcopy
import json
from types import SimpleNamespace

from asrs_performance import performance_context
from asrs_workload import PROTOCOL, service_conditions
from cdea_observation_goals import resource_comparison_goals
from evidence_ledger import EvidenceLedger
from native_main_experiment import ROOT
from observation_helpers import resource_type
from paired_cdea_development import install_denials
from route_cdea_paired_preflight import raw_cache


def append(ledger,tool,args,raw):
    ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_type="tool",action_name=tool,
                                  action_input=args,observation=raw,error=None))


def cpu_control(cache):
    def read(envelope):
        ledger=EvidenceLedger("boutique")
        append(ledger,"GetAlerts",{},json.dumps(envelope))
        return ledger
    alerts=cache["GetAlerts:{}"]
    ledger=read(alerts)
    rows=performance_context(ledger,observable=True)["rows"]
    candidates={r["target"][4:] for r in rows if r.get("cpu_signal",{}).get("latency_increases")}
    assert candidates and all(resource_comparison_goals(ledger)[app]["cpu"] for app in candidates)
    without=deepcopy(alerts)
    for row in without["alerts"]:
        row["evidence"]=[line for line in row["evidence"] if not line.startswith("RESOURCE_SATURATION [cpu_cfs]")]
    assert not any("cpu" in resource_comparison_goals(read(without)).get(a,{}) for a in candidates)
    return dict(open_supply_vs_demand=len(candidates),no_throttle_removed_goal=True,
                limit="same_service_window_aggregate_not_single_pod_mechanism")


def route_control(cache):
    captured=[]
    for key,raw in cache.items():
        tool,_,wire=key.partition(":")
        if tool!="DescribeResource" or not isinstance(raw,str):
            continue
        args=json.loads(wire)
        if args.get("namespace")=="boutique" and resource_type(args) in ("pods","replicasets","deployments","services"):
            captured.append((args,raw))
    def collect(omit=None, remove_endpoints=False):
        ledger=EvidenceLedger("boutique")
        for args,raw in captured:
            if resource_type(args)==omit:
                continue
            if remove_endpoints and resource_type(args)=="services":
                raw="\n".join(line for line in raw.splitlines() if not line.startswith("Endpoints:"))
            append(ledger,"DescribeResource",args,raw)
        return ledger
    def supported(ledger):
        found=[]
        for args,_ in captured:
            if resource_type(args)!="services":
                continue
            c,meta=service_conditions(ledger,dict(root_cause=PROTOCOL,fault_object="app/"+args["name"]))
            if all(c.conditions[k]=="supported" for k in "BML"):
                assert meta["link_scope"]=="captured_local_route_configuration"
                assert c.conditions["X"]!="supported"
                assert len(c.binding.positive)>=4
                found.append(c.identity)
        return found
    witnesses=supported(collect())
    assert witnesses and not supported(collect(omit="replicasets"))
    assert not supported(collect(remove_endpoints=True))
    return dict(local_protocol_predicates=len(witnesses),unbound_owner_suppressed=True,
                absent_endpoint_suppressed=True,limit="captured_route_not_execution_or_global_exclusion")


if __name__=="__main__":
    install_denials(ROOT)
    base=ROOT/"benchmark"/"boutique"
    checks=dict(cpu=[cpu_control(raw_cache(base/"performance"/k/"tool_cache.json")) for k in ("1","8")],
                route=route_control(raw_cache(base/"service"/"25"/"tool_cache.json")))
    print("NIGHT_CONTROLS "+json.dumps(dict(checks,provider_calls=0,labels_read=0,score_changes=0)))
