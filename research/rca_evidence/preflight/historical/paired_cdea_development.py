"""Label-blind offline selection and immutable paired native CDEA preflight.

This is experiment preparation only. Snapshot tool returns enter deterministic
ledger/planner checks locally. No model client, API keys, labels or scores.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from types import SimpleNamespace as NS

PIN="6e0520f71520d91bec264484876157eb3b904a23"
ORDER_SEED="boutique-native-cdea-paired-dev-mechanism-v1"
CASE_ID_EXCLUDE={"9","24","79","92"}
SCAN_PER_CATEGORY=12
PREFIX_CAP=14
GROUP_PROBES_PER_CASE=2
TOOLS=("GetAlerts","GetResources","DescribeResource","GetClusterConfiguration","GetAppYAML",
       "GetErrorLogs","GetRecentLogs","GetServiceDependencies","CheckNodeServiceStatus",
       "CheckServiceConnectivity","ListCodeFiles","GetSourceCode")
# Deliberately limited to locally registered frozen snapshot API methods.
SETTINGS=dict(tools=200,models=200,diagnostic_tokens=4096,review_tokens=16384)
MODEL="qwen3.8-flash"
SEED=20261208
ARMS=("native_baseline","native_cdea")


def read(path):
    return json.loads(path.read_text())


def write(path,value):
    path.write_text(json.dumps(value,sort_keys=True,ensure_ascii=False,indent=2)+"\n")


def order(value):
    return hashlib.sha256((ORDER_SEED+":"+value).encode()).hexdigest()


def install_denials(root):
    labels=(root/"process-label").resolve()
    def guard(event,args):
        if event in ("socket.connect","socket.getaddrinfo","socket.sendto"):
            raise AssertionError("Network access blocked in paired offline preflight")
        if event=="open" and isinstance(args[0],(str,bytes,os.PathLike)):
            name=Path(os.fsdecode(args[0])).resolve()
            if name==labels or name.is_relative_to(labels):
                raise AssertionError("Opening any official reference label is forbidden in preflight")
    sys.addaudithook(guard)
    try:
        (labels/"blind-label-guard-probe").open("rb")
    except AssertionError:
        return
    raise AssertionError("Label denial not proven")


def categories(root):
    found={}
    skipped=0
    for cat in sorted((root/"benchmark/boutique").iterdir()):
        if not cat.is_dir() or not re.fullmatch(r"[a-z_]+",cat.name):
            continue
        for base in sorted(cat.iterdir()):
            if not base.is_dir() or not re.fullmatch(r"[0-9]+",base.name):
                continue
            if base.name.lstrip("0") in CASE_ID_EXCLUDE:
                skipped+=1
                continue
            # Stat only. No metadata, label contents or solution field used
            # to select candidate rows. Production data fingerprints are
            # checked later by the official plan preparation machinery.
            if all((base/n).is_file() for n in ("tool_cache.json","metadata.json")) and (
                    root/"process-label/boutique"/cat.name/base.name/"milestone.json").is_file():
                found.setdefault(cat.name,[]).append("boutique/"+cat.name+"/"+base.name)
    if len(found)<3:
        raise AssertionError("Fewer than three eligible native benchmark categories")
    return {c:sorted(v,key=order) for c,v in found.items()},skipped


def row_names(raw):
    tables=[]
    if not isinstance(raw,str):
        return tables
    lines=raw.strip().splitlines()
    if not lines or lines[0].split()[:1]!=["NAME"]:
        return tables
    for line in lines[1:]:
        words=line.split()
        if len(words)>=2 and re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?",words[0]):
            tables.append((words[0],words[2] if len(words)>2 else ""))
    return tables


def classify(raw,error,tool):
    from observation_helpers import response_status
    if error:
        return "tool_error"
    if tool=="CheckServiceConnectivity" and isinstance(raw,str) and raw.strip()=="Connection failed":
        return "capture_or_failure_ambiguous"
    verdict=response_status(raw)
    return "observed" if verdict=="observed" else "not_observed"


def scan_case(root,case,native,rt):
    from cdea_actions import validated_arguments
    from observation_helpers import action_key
    from cdea_online_state import OnlineLedger
    from native_cdea_acquisition import NativeCDEA
    from cdea_mechanism_context import mechanism_pool
    from cdea import advice_decision

    _,category,_=case.split("/")
    namespace=native.DEFAULT_NAMESPACE["boutique"]
    registry=native.build_tool_registry(native.create_k8s_tools(str(root/"benchmark"/case),
                                        system=native.TOOL_SYSTEM["boutique"],fault_category=category))
    executor=native.ToolExecutor(registry)
    ledger=OnlineLedger(namespace,rt.component,rt.component.load_rules())
    acq=NativeCDEA(ledger,NS(remaining=SETTINGS["tools"]),registry,rt.component,rt.component.load_rules())
    opened=set()
    checked_groups=set()
    probes=[]
    group_trials=[]
    recorded_ids={}
    first_observed_ml=None
    picked=None
    priority_set_size=0

    def probe(tool,args,*,append):
        if tool not in TOOLS or tool not in registry:
            return None
        wire=validated_arguments(tool,args,registry,namespace)
        if wire is None:
            return None
        identity=action_key(tool,wire)
        if append and identity in opened:
            return None
        if identity not in recorded_ids:
            got=executor.execute(tool,wire)
            raw=got.get("observation")
            error=got.get("error")
            measured=classify(raw,error,tool)
            recorded_ids[identity]=(wire,raw,error,measured)
        wire,raw,error,measured=recorded_ids[identity]
        result=dict(tool=tool,status=measured,
                    sha256=hashlib.sha256((raw if isinstance(raw,str) else "").encode()).hexdigest())
        if append:
            opened.add(identity)
            probes.append(result)
            ledger.append(NS(step_id=len(probes),action_type="tool",action_name=tool,
                        action_input=wire,observation=raw,error=error))
        return raw,result

    def inspect(stage):
        nonlocal first_observed_ml, picked,priority_set_size
        if not ledger.entries or len(group_trials)>=GROUP_PROBES_PER_CASE:
            return
        planned,_=acq._plan()
        if not planned:
            return
        q,checks,_=planned
        checks,_=mechanism_pool(checks,SETTINGS["tools"])
        decision=advice_decision(q,checks,SETTINGS["tools"],"cdea",
                                  contrast_ledger=ledger,candidate_state=ledger.state)
        by={c.signature:c for c in checks}
        feasible={x["signature"] for x in decision.get("nominal_plans",[])
                  if x["calls"] is not None and not x["search_limited"]}
        rank=decision.get("candidate_value_priority",{})
        prospective=[]
        for first,offers in rank.get("nway_test_opportunities",{}).items():
            if first not in feasible:
                continue
            for row in offers:
                prospective.append((0,tuple(row["batch"]),row["condition"],
                    len(row["targets"])+len(row["other_candidates"])))
        # Typed singleton or complete M/L group is weaker than an admitted
        # N-way contrast but still a relevant separate mechanism stratum.
        for first in sorted(feasible):
            c=by[first]
            for label,goal,candidate,axis in c.candidate_groups:
                key=(label,goal,candidate,axis)
                if (axis in ("M","L") and first in goal and goal<=by.keys() and 1<=len(goal)<=4
                        and all(key in by[x].candidate_groups
                            and (label,goal) in by[x].read_groups
                            and (label,goal,axis) in by[x].condition_groups for x in goal)):
                    prospective.append((1,tuple(sorted(goal)),axis,0))
        for tier,group,axis,size in sorted(set(prospective)):
            if tier==1 and first_observed_ml is not None:
                continue # keep remaining probe budget for later strict opportunity
            if tier==1 and len(group_trials)>=1:
                continue # reserve at least one actual callback for N-way
            k=(tier,group,axis)
            if k in checked_groups or len(group_trials)>=GROUP_PROBES_PER_CASE:
                continue
            checked_groups.add(k)
            readbacks=[]
            for signature in group:
                check=by.get(signature)
                if check is None:
                    break
                item=probe(check.tool,check.arguments,append=False)
                if item is None:
                    break
                readbacks.append(item[1])
            complete=(len(group)==len(readbacks) and all(x["status"]=="observed" for x in readbacks))
            audit=dict(stage=stage,kind="admitted_nway" if tier==0 else "admitted_ML_not_nway",
                       tested_axis=axis,cohort_size=size,read_count=len(group),
                       readbacks=readbacks,all_snapshot_returns_observed=complete,
                       no_claim_of_causal_effect=True)
            group_trials.append(audit)
            if complete and tier==0:
                picked=audit
                priority_set_size=size
                return
            if complete:
                first_observed_ml=audit

    def observed_seed(tool,a):
        if len(probes)>=PREFIX_CAP or picked is not None:
            return None
        ret=probe(tool,a,append=True)
        if ret is not None:
            inspect(len(probes))
            return ret[0]
        return None

    observed_seed("GetAlerts",{})
    observed_seed("GetClusterConfiguration",{})
    tables={}
    for kind in ("pods","deployments","replicasets","services"):
        tables[kind]=row_names(observed_seed("GetResources",dict(namespace=namespace,resource_type=kind)))
    # Prefer already displayed abnormal pods within the bounded read prefix.
    # Remaining priorities depend only on visible inventory and a fixed hash.
    pods=sorted(tables["pods"],key=lambda x:(x[1]=="Running",order(case+"/"+x[0])))[:3]
    related=set()
    for name,_ in pods:
        raw=observed_seed("DescribeResource",dict(namespace=namespace,resource_type="pods",name=name))
        if isinstance(raw,str):
            m=re.search(r"(?m)^Controlled By:\s*ReplicaSet/([a-z0-9.-]+)\s*$",raw)
            if m:
                related.add(m.group(1))
    for kind,limit in (("replicasets",2),("deployments",2),("services",1)):
        available={name for name,_ in tables[kind]}
        if kind=="replicasets":
            available|=related
        values=sorted(available,key=lambda h:(h not in related,order(case+"/"+h)))[:limit]
        for name in values:
            observed_seed("DescribeResource",dict(namespace=namespace,resource_type=kind,name=name))
    best=picked or first_observed_ml
    return dict(case=case,registered_tools=sorted(registry),prefix_read_count=len(probes),
                prefix=probes,observed_prefix_returns=sum(x["status"]=="observed" for x in probes),
                largest_scoped_N=priority_set_size,group_trials=group_trials,opportunity=best)


def pick(scans):
    # No diagnosic output exists in this process. Prefer only capability
    # reachability strata; do not score the content of a return or prediction.
    ok=[r for r in scans if r.get("observed_prefix_returns",0)>0]
    strict=[r for r in ok if (r.get("opportunity") or {}).get("kind")=="admitted_nway"]
    weak=[r for r in ok if (r.get("opportunity") or {}).get("kind")=="admitted_ML_not_nway"]
    orderrow=lambda r:order(r["case"])
    chosen=[min(strict or weak or ok,key=orderrow)] if ok else []
    for row in sorted(ok,key=orderrow):
        if len(chosen)>=3:
            break
        if row["case"].split("/")[1] not in {x["case"].split("/")[1] for x in chosen}:
            chosen.append(row)
    if len(chosen)!=3:
        raise AssertionError("Fewer than three observed distinct categories")
    return chosen


def main(root,out):
    root=root.resolve()
    install_denials(root)
    from adapters import engine
    from native_baseline import native_module
    from native_main_experiment import make_plan,verify_plan,envelope,load_cohort
    from copy import deepcopy
    choices,excluded=categories(root)
    with engine(root) as rt:
        native=native_module(root)
        scans=[scan_case(root,case,native,rt)
               for cat in sorted(choices,key=order) for case in choices[cat][:SCAN_PER_CATEGORY]]
    chosen=pick(scans)
    cases=[r["case"] for r in chosen]
    write(out/"cohort.json",dict(schema=1,purpose="development_only_not_confirmatory_test",cases=cases))
    cohort,digest=load_cohort(out/"cohort.json")
    obj=make_plan(root,cohort,cohort_digest=digest,model=MODEL,temperature=0.0,qwen=False,
                  settings=SETTINGS,seed=SEED,shared_output_protocol=True,provider_timeout_seconds=300,
                  selected_arms=ARMS,stateful_cdea=True)
    assert obj["code_revision"]==PIN
    assert verify_plan(root,obj)==obj
    assert obj["arms"]==list(ARMS) and all(sorted(x["arms"])==sorted(ARMS) for x in obj["assignments"])
    assert envelope(obj)["planned_runs"]==6 and envelope(obj)["live_model_requests"]==0
    assert obj["arm_flags"]=={"native_baseline":{"cdea":False,"asrs":False},"native_cdea":{"cdea":True,"asrs":False}}
    rejected=[]
    variants={
        "missing_arm":lambda p:p["assignments"][0]["arms"].pop(),
        "foreign_arm":lambda p:p["assignments"][0]["arms"].__setitem__(0,"native_asrs"),
        "swapped_arm_order":lambda p:p["assignments"][0]["arms"].reverse(),
        "swapped_case_order":lambda p:p["assignments"].reverse(),
        "changed_temperature":lambda p:p.__setitem__("temperature",0.1),
        "changed_frozen_case_hash":lambda p:p["assignments"][0]["files"].__setitem__("metadata.json","0"*64),
    }
    for name,alter in variants.items():
        other=deepcopy(obj);alter(other)
        try:verify_plan(root,other)
        except ValueError:rejected.append(name)
        else:raise AssertionError("Frozen-plan tampering was not rejected")
    status=dict(cases=cases,selection_seed=ORDER_SEED,eligible_category_sizes={c:len(v) for c,v in choices.items()},
        repeated_cases_excluded=sorted(CASE_ID_EXCLUDE,key=int),excluded_directories=excluded,
        selected=[dict(case=r["case"],opportunity=r.get("opportunity"),
                       observed_prefix_returns=r["observed_prefix_returns"]) for r in chosen],
        label_availability_stat_only=True,label_read_denial_verified=True,network_denial_active=True,
        observed_case_count=len(scans),cases_with_complete_nway=sum((r.get("opportunity") or {}).get("kind")=="admitted_nway" for r in scans),
        cases_with_complete_ML_only=sum((r.get("opportunity") or {}).get("kind")=="admitted_ML_not_nway" for r in scans),
        preselected_cap_per_category=SCAN_PER_CATEGORY,max_prefix_reads_per_case=PREFIX_CAP,
        max_group_readbacks_per_case=GROUP_PROBES_PER_CASE,mutations_rejected=rejected,
        purpose="mechanism_enriched_development_not_population_estimate",
        plan_id=obj["plan_id"],revision=obj["code_revision"],planned=envelope(obj))
    controls=dict(plan_id=obj["plan_id"],comparison="native_cdea minus native_baseline",paired_unit="case",
        primary="official Top1 JRA: exact joint object and fault type",secondary=[
          "official Top1 CA and FA", "correct/wrong/uncompleted per arm", "chargeable model/tool calls",
          "provider input/output/total tokens with usage coverage denominator",
          "invalid actions; native vs auto acquisition; valid candidate span user/reference stages",
          "admitted M/L opportunity vs observed discriminator; Top3 exact pair only supplementary"],
        failure_handling=[
          "Publish status and actual completed/scored arms out of six. Missing, stopped, malformed, provider failure, and scored incorrect are separate.",
          "Primary paired comparison only on both genuinely completed and officially scored cases; report common denominator plus complete planned matrix, no selective dropping.",
          "For each paired case show native→CDEA change as gain/loss/same and report JRA counts before percentage.",
          "Report planned-denominator partial-identification bounds for each arm: lower=known correct/3; upper=(known correct+uncompleted or unscored)/3.",
          "No automatic retries, case replacement or extra arms. Do not treat failure to fetch as refutation.",
        ],
        spending=dict(paid_authorized=False,provider_calls=0,total_hard_token_cap="not approved; new explicit approval and verified guard required",
          nominal_call_ceiling_per_arm=200,diagnosis_output_limit_request_setting=4096,
          notes="Nominal per-run/provider settings do not establish a cumulative paid cap."),
        inference="Mechanism-enriched development pilot; not population improvement, optimal ranking or incremental ASRS evidence.")
    write(out/"analysis-controls.json",controls)
    status["analysis_controls_sha256"]=hashlib.sha256((out/"analysis-controls.json").read_bytes()).hexdigest()
    write(out/"plan.json",obj)
    write(out/"selection-summary.json",status)
    write(out/"bounded-candidate-scan.json",scans)
    print("PAIRED_PREFLIGHT "+json.dumps(status))


if __name__=="__main__":
    main(Path(sys.argv[1]),Path(sys.argv[2]))
