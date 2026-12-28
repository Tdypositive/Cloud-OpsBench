from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace as NS
import importlib.util,json
from evidence_ledger import EvidenceLedger
from asrs_code_defect import code_conditions, CAUSES, app_binding
from asrs_workload import top_field
from code_semantic_review import effect_context, prepare_packet, MAX_FILES, MAX_SOURCE_CHARS
from performance_code_scope import listed_paths
from paired_cdea_development import install_denials
root=Path.cwd()
spec=importlib.util.spec_from_file_location("recorded_tools",root/"agents/cloudops_skill_agent/tools/snapshot.py")
native=importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)
read=lambda p:json.loads(p.read_bytes())
def add(ledger,name,args,raw):
    ledger.append(NS(step_id=len(ledger.entries)+1,action_name=name,action_input=args,observation=raw if isinstance(raw,str) else json.dumps(raw,ensure_ascii=False),error=None))
def per_case(path):
    meta=read(path/"metadata.json")
    ns=meta.get("namespace") or native.SYSTEM_CONFIG["boutique"]["default_namespace"]
    k=native.KubernetesTools(str(path),system="boutique",namespace=ns)
    alerts=k.GetAlerts()
    outcomes=Counter()
    ready=[]
    for app in sorted(k.code_services & k.app_services):
        ledger=EvidenceLedger(ns)
        add(ledger,"GetAlerts",{},alerts)
        if app in k.log_services:
            args=dict(namespace=ns,service_name=app)
            add(ledger,"GetErrorLogs",args,k.GetErrorLogs(**args))
            add(ledger,"GetRecentLogs",args,k.GetRecentLogs(**args))
        effect=effect_context(ledger,app)
        if effect["status"]!="positive_scoped_effect":
            outcomes[effect["status"]]+=1
            continue
        add(ledger,"DescribeResource",dict(namespace=ns,resource_type="deployments",name=app),
              k.DescribeResource("deployments",app,ns))
        if app_binding(ledger,app)[0].verdict=="unknown":
            add(ledger,"GetAppYAML",dict(app_name=app),k.GetAppYAML(app))
        if app_binding(ledger,app)[0].verdict!="supported":
            outcomes["binding_not_supported"]+=1
            continue
        listing=k.ListCodeFiles(app)
        files=listed_paths(listing,app)
        if not files or len(files)>MAX_FILES:
            outcomes["bounded_source_unavailable"]+=1
            continue
        add(ledger,"ListCodeFiles",dict(app_name=app),listing)
        total=0
        for file in files:
            src=k.GetSourceCode(app,file)
            total+=len(src) if isinstance(src,str) else 0
            if total>MAX_SOURCE_CHARS:break
            add(ledger,"GetSourceCode",dict(app_name=app,file_path=file),src)
        if total>MAX_SOURCE_CHARS:outcomes["bounded_source_limit"]+=1;continue
        dispositions=set()
        for cause in sorted(CAUSES):
            c,i=code_conditions(ledger,dict(root_cause=cause,fault_object="app/"+app),observable=True)
            dispositions.add(prepare_packet(ledger,c,i)["status"])
        assert len(dispositions)==1
        [status]=dispositions
        outcomes[status]+=1
        if status=="ready_for_code_comparison":
            positive=[e for e in effect["effects"] if e["effect_eligible"]]
            ready.append(dict(file_count=len(files), effect_count=len(positive),
                 typed_positive=any(bool(e.get("compatible_code_causes")) for e in positive),
                 structured_local_log=any(e.get("source") in {"GetErrorLogs","GetRecentLogs"} for e in positive)))
    return outcomes,ready

def code_scope_opportunities(used):
    touched=set(used)|{"boutique/codedefect/9","boutique/codedefect/24","boutique/codedefect/79","boutique/codedefect/92"}
    num=0
    all_counts=Counter()
    qualified=[]
    for p in sorted((root/"benchmark/boutique/codedefect").iterdir()):
        case="boutique/codedefect/"+p.name
        if not p.name.isdigit() or case in touched or not (p/"tool_cache.json").is_file() or not (p/"metadata.json").is_file():
            continue
        num+=1
        with redirect_stdout(StringIO()):
            outcomes,ready=per_case(p)
        all_counts.update(outcomes)
        if ready:
            qualified.append(dict(case=case,ready_candidate_scopes=len(ready),
                typed=any(x["typed_positive"] for x in ready),
                local_log=any(x["structured_local_log"] for x in ready),
                files=min(x["file_count"] for x in ready)))
    return dict(cases_screened=num,qualifying_cases=qualified,local_scope_outcomes=dict(all_counts))
