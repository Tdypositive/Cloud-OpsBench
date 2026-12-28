from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace as NS
import importlib.util,json,re
from evidence_ledger import EvidenceLedger
from asrs_workload import PORT, service_conditions, top_field, recorded_endpoints_table
from observation_helpers import field, resource_type, named
from paired_cdea_development import install_denials
root=Path.cwd()
spec=importlib.util.spec_from_file_location("recorded_tools",root/"agents/cloudops_skill_agent/tools/snapshot.py")
native=importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)
read=lambda p:json.loads(p.read_bytes())
originally_named_historical={"boutique/service/25","boutique/service/53","boutique/service/54"}
def forms(cache, ns, kind):
    name=set()
    for key,value in cache.items():
        if not key.startswith("DescribeResource:") or not isinstance(value,str):continue
        try: a=json.loads(key.split(":",1)[1])
        except (ValueError,TypeError):continue
        if a.get("namespace")==ns and resource_type(a) in kind and isinstance(a.get("name"),str):
            name.add(a["name"])
    return sorted(name)
def add(ledger, name, args, raw):
    ledger.append(NS(step_id=len(ledger.entries)+1,action_name=name,action_input=args,observation=raw,error=None))
def run_case(path):
    doc=read(path/"metadata.json")
    raw=read(path/"tool_cache.json")
    ns=doc.get("namespace") or native.SYSTEM_CONFIG["boutique"]["default_namespace"]
    k=native.KubernetesTools(str(path),system="boutique",namespace=ns)
    routes={}
    for app in forms(raw,ns,{"service","services","svc"}):
        if app not in k.app_services:continue
        service=k.DescribeResource("services",app,ns)
        if not isinstance(service,str) or not named(service,ns,app):
            continue
        name=top_field(service,"TargetPort") or ""
        if not re.fullmatch(r"(?=[a-z0-9-]*[a-z])[a-z0-9-]+/(TCP|UDP|SCTP)",name):
            continue
        ledger=EvidenceLedger(ns)
        def scoped(kind,n,r):
            add(ledger,"DescribeResource",dict(resource_type=kind,namespace=ns,name=n),r)
        scoped("services",app,service)
        for pod in forms(raw,ns,{"pods"}):
            result=k.DescribeResource("pods",pod,ns)
            if not isinstance(result,str) or not named(result,ns,pod):continue
            owner=field(result,"Controlled By")
            if not owner.startswith("ReplicaSet/"):continue
            replica=owner.partition("/")[2]
            r=k.DescribeResource("replicasets",replica,ns)
            if not isinstance(r,str) or not named(r,ns,replica) or field(r,"Controlled By")!="Deployment/"+app:
                continue
            scoped("pods",pod,result)
            if not any(e["args"].get("name")==replica and e["args"].get("resource_type")=="replicasets" for e in ledger.entries):
                scoped("replicasets",replica,r)
        scoped("deployments",app,k.DescribeResource("deployments",app,ns))
        add(ledger,"GetAppYAML",dict(app_name=app),k.GetAppYAML(app))
        c,i=service_conditions(ledger,dict(root_cause=PORT,fault_object="app/"+app))
        status=i.get("named_target_status") or "validator_prerequisite_unresolved"
        state="unmeasured"
        if status=="named_target_not_declared_by_template":
            args={"resource_type":"endpoints","namespace":ns,"name":app}
            add(ledger,"GetResources",args,k.GetResources(**args))
            state,_,_=recorded_endpoints_table(ledger,app)
        routes[app]=(status,state)
    return routes

def current_opportunities(used):
    """Enumerate native route observations. This is not acceptance evidence."""
    touched=set(used)
    total=0
    cases_with_named=0
    cases_with_mismatch=set()
    cases_with_empty=set()
    stat=Counter()
    for folder in sorted((root/"benchmark/boutique/service").iterdir()):
        if not folder.name.isdigit() or not (folder/"metadata.json").is_file() or not (folder/"tool_cache.json").is_file():
            continue
        total+=1
        with redirect_stdout(StringIO()):
            rows=run_case(folder)
        if rows:cases_with_named+=1
        case="boutique/service/"+folder.name
        for status,state in rows.values():
            stat[(status,state)]+=1
            if status=="named_target_not_declared_by_template":
                cases_with_mismatch.add(case)
                if state=="explicit_empty":cases_with_empty.add(case)
    return dict(cases_scanned=total,named_route_cases=cases_with_named,
                observed_named_conflict_with_empty_endpoints=sorted(cases_with_empty-touched-originally_named_historical))
