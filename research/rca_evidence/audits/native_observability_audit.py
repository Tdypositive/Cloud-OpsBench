"""Read-only, label-free native-tool availability survey.

Probe public native tools over the declared service domain in every discovered
snapshot. Results are offline design-time aggregate metadata, NOT an oracle
available to the running Agent. A nonempty return is not causal proof.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"agents/cloudops_skill_agent"))
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
from tools.cloudops import create_k8s_tools,build_tool_registry
from tools.snapshot import SYSTEM_CONFIG,BOUTIQUE_CODE_SERVICES
from runtime.core import ToolExecutor
from performance_code_scope import listed_paths

SYSTEMS={"boutique":"boutique","trainticket":"train-ticket"}
RESOURCES=("pods","services","deployments","endpoints","nodes","events",
           "resourcequota","serviceaccounts","persistentvolumeclaims","networkpolicies")
CLUSTER={"nodes"}

def classify(result,tool):
    if not result.get("success") or result.get("error"):
        return "execution_error"
    raw=result.get("observation")
    if not isinstance(raw,str) or not raw.strip():
        return "empty_return"
    s=raw.strip()
    if s.lower().startswith(("error:","an unexpected error","tool execution failed")):
        return "unavailable_or_invalid"
    if re.match(r"^(no (active metric anomalies|recent logs|error logs|resources found)|no resources)",s,re.I):
        return "explicit_empty_observation"
    if s=="Connection failed":
        # Native cache miss is rendered identically to connection failure.
        return "connection_failed_or_unrecorded"
    if s in {"[]","{}","null","None"}:
        return "empty_return"
    return "nonempty_return"

def survey_case(path,system,category):
    config=SYSTEM_CONFIG[system]
    ns=config["default_namespace"]
    counts=defaultdict(Counter)
    case_meta={"registered_tools":[],"resource_yaml_supported":False,
               "listed_source_files":0,"complete_source_scopes":0,
               "source_scopes_with_listings":0,"app_scopes":len(config["app_services"])}
    # Native tools load their own recorded inputs. The audit never opens
    # metadata/ground-truth, score, process labels, or unlisted source paths.
    with redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
        registry=build_tool_registry(create_k8s_tools(str(path),system=system,fault_category=category))
    executor=ToolExecutor(registry)
    case_meta["registered_tools"]=sorted(registry)
    fields=registry["GetResources"].args_schema.model_fields
    case_meta["resource_yaml_supported"]="output_yaml" in fields
    def read(tool,args,group=None):
        key=group or tool
        if tool not in registry:
            counts[key]["not_registered"]+=1
            return None
        with redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
            result=executor.execute(tool,args)
        status=classify(result,tool)
        counts[key][status]+=1
        return result["observation"] if status=="nonempty_return" else None
    read("GetAlerts",{})
    read("GetClusterConfiguration",{})
    for resource in RESOURCES:
        args={"resource_type":resource}
        if resource not in CLUSTER:
            args["namespace"]=ns
        read("GetResources",args,"GetResources:"+resource)
    for app in config["app_services"]:
        read("GetAppYAML",{"app_name":app})
        read("GetServiceDependencies",{"service_name":app})
    for app in config["log_services"]:
        args={"namespace":ns,"service_name":app}
        read("GetErrorLogs",args)
        read("GetRecentLogs",args)
    # Probe declared code scopes; no guessing paths or reading unlisted files.
    if "ListCodeFiles" in registry:
        for app in BOUTIQUE_CODE_SERVICES:
            raw=read("ListCodeFiles",{"app_name":app})
            paths=listed_paths(raw,app)
            if paths is None:
                case_meta.setdefault("listing_scope_unverified",0)
                case_meta["listing_scope_unverified"]+=1
                continue
            case_meta["source_scopes_with_listings"]+=1
            case_meta["listed_source_files"]+=len(paths)
            success=0
            for name in paths:
                if read("GetSourceCode",{"app_name":app,"file_path":name}) is not None:
                    success+=1
            case_meta["complete_source_scopes"]+=int(success==len(paths))
    return dict(case_meta,returns={k:dict(v) for k,v in sorted(counts.items())})

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    cases=[]
    for name,system in SYSTEMS.items():
        root=ROOT/"benchmark"/name
        if not root.is_dir():
            continue
        for path in sorted(root.glob("*/*/tool_cache.json")):
            cases.append((name,system,path.parent.parent.name,path.parent))
    assert cases and len({p for _,_,_,p in cases})==len(cases)
    groups=defaultdict(lambda:{"cases":0,"returns":defaultdict(Counter),"case_has_nonempty":Counter(),
        "registered_tool_sets":Counter(),"complete_source_scopes":0,"source_scopes_with_listings":0,
        "listed_source_files":0,"resource_yaml_supported_cases":0,"case_load_errors":0})
    details=[]
    for idx,(name,system,category,path) in enumerate(cases,1):
        group=groups[(name,category)]
        group["cases"]+=1
        try:
            row=survey_case(path,system,category)
        except (OSError,ValueError,TypeError,KeyError) as exc:
            group["case_load_errors"]+=1
            details.append({"case":str(path.relative_to(ROOT/"benchmark")),"load_error_type":type(exc).__name__})
            continue
        details.append(dict(row,case=str(path.relative_to(ROOT/"benchmark"))))
        for k,v in row["returns"].items():
            group["returns"][k].update(v)
            group["case_has_nonempty"][k]+=int(v.get("nonempty_return",0)>0)
        group["registered_tool_sets"][",".join(row["registered_tools"])]+=1
        for k in ("complete_source_scopes","source_scopes_with_listings","listed_source_files"):
            group[k]+=row[k]
        group["resource_yaml_supported_cases"]+=int(row["resource_yaml_supported"])
        if idx%50==0:
            print(json.dumps({"survey_progress":idx,"discovered_cases":len(cases)}),flush=True)
    aggregate=[dict(g,system=name,category=category) for (name,category),g in sorted(groups.items())]
    total=Counter()
    for g in aggregate:
        for v in g["returns"].values():
            total.update(v)
    result={"scope":"native_registered_tools_offline_availability_not_causal_sufficiency",
        "discovery":"benchmark/<system>/<category>/<case>/tool_cache.json",
        "discovered_cases":len(cases),"case_load_errors":sum(g["case_load_errors"] for g in aggregate),
        "return_counts":dict(total),"groups":aggregate,"cases":details,
        "nonempty_is_not_sufficiency":True,"unavailable_is_not_refuted":True,
        "unprobed_named_resources_or_ports_not_declared_unavailable":True,
        "not_probed":["arbitrary named DescribeResource scope","connectivity ports","node service status"],
        "no_registered_dedicated_interface":["request_distributed_trace","source_to_deployed_binary_attestation",
            "executed_code_branch_trace","controlled_repair_or_intervention","complete_counterfactual_rival_elimination"],
        "new_model_requests":0,"label_reads":0}
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,sort_keys=True,indent=2)
    print(json.dumps({k:v for k,v in result.items() if k!="cases"},sort_keys=True),flush=True)
    assert len(details)==len(cases)

if __name__=="__main__":
    main()
