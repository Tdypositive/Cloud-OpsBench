"""Freeze a small Service RCA comparison without references or provider calls."""
import argparse
from collections import Counter
import contextlib
from hashlib import sha256
import io
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from cdea_backend_routes import endpoint_list
from cdea_endpoint_discovery import inventory_map
from asrs_workload import service_port, top_field
from native_main_experiment import ROOT, arm_path, arm_record, envelope, make_plan, verify_plan, write_execution
from observation_helpers import named, resource_type
from paired_cdea_development import install_denials
from paired_cdea_execution_preflight import reply_fixture
from run_development import write

SEED=20261213
STRATIFICATION="service-route-local-observability-v1"
ARMS=("native_baseline","native_cdea")
SETTINGS=dict(tools=200,models=200,diagnostic_tokens=4096,review_tokens=16384)
PROPOSED_CAP=5_000_000


def raw_cache(path):
    # Only the scenario's captured tool cache, not metadata, scorer, label,
    # a known diagnosis or previous benchmark outcome.
    assert path.is_file() and path.stat().st_size<=20_000_000
    return json.loads(path.read_text())


def structural_profile(path):
    cache=raw_cache(path)
    tables=[]
    details={}
    for key,raw in cache.items():
        tool,sep,wire=key.partition(":")
        if not sep or tool not in ("GetResources","DescribeResource") or not isinstance(raw,str):
            continue
        try:
            args=json.loads(wire)
        except ValueError:
            continue
        if not isinstance(args,dict) or args.get("namespace")!="boutique":
            continue
        kind=resource_type(args)
        if (tool=="GetResources" and kind=="pods" and not args.get("name")
                and not args.get("label_selector") and not args.get("show_labels")):
            if (table:=inventory_map(raw)) is not None:
                tables.append(table)
        if tool=="DescribeResource" and kind in ("service","services","svc"):
            name=args.get("name")
            if isinstance(name,str) and named(raw,"boutique",name):
                details.setdefault(name,set()).add(raw)
    table=tables[0] if tables and all(t==tables[0] for t in tables) else {}
    by_address=Counter(ip for _,(ip,status) in table.items() if ip)
    running={ip for _,(ip,status) in table.items() if ip and status=="Running" and by_address[ip]==1}
    single,multi,mapped_multi=0,0,0
    for versions in details.values():
        if len(versions)!=1:
            continue
        raw=next(iter(versions))
        route=service_port(raw)
        endpoints=endpoint_list(top_field(raw,"Endpoints"))
        if not route or not endpoints or any(port!=route[1] for _,port in endpoints):
            continue
        if len(endpoints)==1:
            single+=1
        else:
            multi+=1
            if all(ip in running for ip,_ in endpoints):
                mapped_multi+=1
    return dict(single_endpoint_services=single,multi_endpoint_services=multi,
                multi_with_unique_pod_inventory=mapped_multi)


def cohort(root):
    profiles={}
    for path in (root/"benchmark/boutique/service").iterdir():
        if path.is_dir() and re.fullmatch(r"[0-9]+",path.name) and (path/"tool_cache.json").is_file():
            profiles["boutique/service/"+path.name]=structural_profile(path/"tool_cache.json")
    order=sorted(profiles,key=lambda case:sha256((STRATIFICATION+":"+case).encode()).hexdigest())
    mapped=[c for c in order if profiles[c]["multi_with_unique_pod_inventory"]]
    multi=[c for c in order if profiles[c]["multi_endpoint_services"]]
    controls=[c for c in order if profiles[c]["single_endpoint_services"]
              and not profiles[c]["multi_endpoint_services"]]
    if mapped:
        target=mapped[0]
        stage="multi_endpoint_with_inventory"
    elif multi:
        target=multi[0]
        stage="multi_endpoint_without_complete_inventory_no_endpoint_discovery_claim"
    else:
        if len(controls)<2:
            raise AssertionError("Insufficient scoped Service controls; no plan frozen")
        target=controls[0]
        stage="single_endpoint_only_no_multireplica_claim"
    references=[c for c in controls if c!=target]
    if not references:
        raise AssertionError("No distinct predefined single-endpoint control")
    cases=[target,references[0]]
    return dict(schema=1,stratification=STRATIFICATION,scanned=len(profiles),
                multi=len(multi),multi_with_inventory=len(mapped),single_only=len(controls),
                target_class=stage,cases=cases,selected_structure={c:profiles[c] for c in cases},
                purpose="development_only_not_confirmatory")


def smoke(plan,out):
    from openai.types.chat import ChatCompletion
    from native_baseline import execute as baseline
    from native_treatment import execute as treatment
    assert plan["arms"]==list(ARMS) and len(plan["assignments"])==2
    counters=[]
    for assignment in plan["assignments"]:
        case=assignment["case"]
        for arm in assignment["arms"]:
            calls=[]
            def fake(**request):
                assert request["model"]==plan["model"] and request["temperature"]==plan["temperature"]
                assert request["max_tokens"]==SETTINGS["diagnostic_tokens"]
                calls.append(True)
                return ChatCompletion.model_validate(reply_fixture())
            sdk=NS(chat=NS(completions=NS(create=fake)))
            path=arm_path(out,case,arm)
            with contextlib.redirect_stdout(io.StringIO()):
                if arm=="native_baseline":
                    baseline(ROOT,case,path,model=plan["model"],temperature=plan["temperature"],
                             steps=SETTINGS["models"],diagnostic_tokens=SETTINGS["diagnostic_tokens"],
                             qwen=False,endpoint="https://offline.invalid/v1",
                             secret="offline-fixture-never-provider",fixture=fake,shared_output_protocol=True,
                             provider_timeout_seconds=plan["provider_timeout_seconds"])
                else:
                    treatment(ROOT,case,path,cdea=True,asrs=False,settings=SETTINGS,model=plan["model"],
                              temperature=plan["temperature"],qwen=False,sdk=sdk,stateful_cdea=True,
                              shared_output_protocol=True)
            write_execution(path,arm,plan,0.0,fixture=True)
            result=arm_record(path,case,arm,plan,allow_fixture=True)
            assert result["status"]=="accept" and result["model_calls"]==len(calls)==1
            counters.append(dict(case=case,arm=arm,offline_fixture_calls=len(calls)))
    return counters


def main(out):
    install_denials(ROOT)
    frozen_cohort=cohort(ROOT)
    out.mkdir(mode=0o700,exist_ok=False)
    write(out/"cohort.json",frozen_cohort)
    digest=sha256((out/"cohort.json").read_bytes()).hexdigest()
    plan=make_plan(ROOT,frozen_cohort["cases"],cohort_digest=digest,
                   model="qwen3.8-flash",temperature=0.0,qwen=False,
                   settings=SETTINGS,seed=SEED,provider_timeout_seconds=300,
                   selected_arms=ARMS,stateful_cdea=True,shared_output_protocol=True)
    verify_plan(ROOT,plan)
    assert envelope(plan)["planned_runs"]==4 and plan["automatic_retries"]==0
    assert not any(x["asrs"] for x in plan["arm_flags"].values())
    write(out/"plan.json",plan)
    with TemporaryDirectory() as tmp:
        proof=smoke(plan,Path(tmp))
    controls=dict(primary="Official Top1 JRA (exact fault object and type)",paired_unit="case",
        readout="For each paired case report win/loss/tie and both classifications, before aggregate; keep missing execution distinct from a wrong diagnosis; do not replace cases.",
        process=["receipt-verified Service/Pod owner and endpoint association",
                 "unmatched endpoints vs new replica-local contrasts, not request execution",
                 "receipt-bound local diagnostic change", "native and automatic tools", "provider token coverage"],
        inference="Two-case development check, not generalization or an ASRS experiment.",
        proposed_external_token_cap=PROPOSED_CAP,cap_user_authorized=False,live_launcher_installed=False)
    write(out/"analysis-controls.json",controls)
    report=dict(provider_calls=0,official_scores_computed=0,labels_read=0,paid_launch_enabled=False,
                algorithm_revision=plan["code_revision"],plan_id=plan["plan_id"],
                two_cases=frozen_cohort["cases"],target_class=frozen_cohort["target_class"],
                cases_screened=frozen_cohort["scanned"],multi_candidates=frozen_cohort["multi"],
                inventory_candidates=frozen_cohort["multi_with_inventory"],
                synthetic_workers=proof,safe_envelope=envelope(plan),proposed_cap=PROPOSED_CAP)
    write(out/"offline-verification.json",report)
    print("ROUTE_PREFLIGHT "+json.dumps(report),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    main(parser.parse_args().out.resolve())
