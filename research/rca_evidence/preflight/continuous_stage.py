"""Assemble a pinned, three-arm RCA batch and test its credential-free execution."""
from hashlib import sha256
import json
from pathlib import Path
import sys

ARMS=["native_baseline","native_cdea","native_cdea_asrs"]
LEDGER=".github/rca-pilot-ledger/continuous-20261214-1953.json"
BRANCH="research/rca-evidence-validation-2026-12-14"
WINDOW="owner_stop_or_cumulative_cap"
PREFIX=sha256(b"[]").hexdigest()
CAP=30_000_000
THIRD_TERMINAL_PREFIX="c03489a894108d221e7c36630fc29027b34c00db79f0909b364b7987b26b7e55"
FOURTH_TERMINAL_PREFIX="6b6462408abbb296cfb303bb077c55d915dddeaaf5258a874d6b67fecba96ba9"
FIFTH_TERMINAL_PREFIX="dbd32d78c3f0545dbb58485f80e8c6486e66b49816d22f8b29758a3b4689f658"
TENTH_TERMINAL_PREFIX="45bc306b53caba15809d1fdc8f465de18b5d0948c744bf56ee91b85f786aabd6"
NINTH_TERMINAL_PREFIX="200883054c7c3281a0eb23f08aace8f9d57c55395b60720015519170cb60adce"
EIGHTH_TERMINAL_PREFIX="c8657effdd06dd8b2afb96f9fc358b5cc66d17c883c5c9f18d30211bba0fe4da"
SEVENTH_TERMINAL_PREFIX="c4178eb0085018243b36adededa52c08ac484dd49ccba58344ab8f4f65c0b94c"
SIXTH_TERMINAL_PREFIX="141add9e8635fb2f05783b18b057ef9e125e05b0d53c4c1b9da6d65e6ccabffa"
SECOND_TERMINAL_PREFIX="c829d809968c4326774e93f161b3ec81200bd265b16f330f1cf05a22e9a76be7"
FIRST_TERMINAL_PREFIX="4d1c8a8de26fd6028cdae2a49a8189a1030b8c759edc72ce611b4a6f89f8f52b"
SEED=202612141953
EXCLUDE={"boutique/codedefect/79","boutique/codedefect/92","boutique/infrastructure/3","boutique/infrastructure/38"}
SOURCE=Path(__file__).resolve().parent

def fix(s,a,b):
    if s.count(a)!=1:
        raise ValueError("An audited staging seam changed")
    return s.replace(a,b)

def read(path):
    return json.loads(path.read_text())

def write(path,d):
    path.write_text(json.dumps(d,sort_keys=True,indent=2)+"\n")

def make(out,*,single_code=False,pair_only=False,fresh=False,followups=False,joint=False,named_pair=False,positive_pair=False,asrs_code_pair=False,asrs_unstarted=False):
    from native_main_experiment import ROOT, make_plan, verify_plan
    from paired_cdea_development import install_denials
    from route_cdea_paired_preflight import SETTINGS
    install_denials(ROOT)
    pools={}
    for lane in ("codedefect","infrastructure"):
        base=ROOT/"benchmark/boutique"/lane
        cases=["boutique/"+lane+"/"+p.name for p in base.iterdir() if p.name.isdigit() and
               (p/"metadata.json").is_file() and (p/"tool_cache.json").is_file()]
        pools[lane]=sorted(set(cases)-EXCLUDE, key=lambda c:sha256((str(SEED)+":"+c).encode()).hexdigest())
    picks=[cases[0] for cases in pools.values()]
    if single_code or pair_only:
        assert picks==["boutique/codedefect/47","boutique/infrastructure/13"]
        picks=picks[:1]
    strata={}
    if fresh:
        strata={"one_service_log_channel":[],"multiple_service_log_channels":[]}
        prior={"boutique/codedefect/47","boutique/codedefect/9","boutique/codedefect/24"}
        for case in pools["codedefect"]:
            if case in prior:
                continue
            sources=set()
            raw=read(ROOT/"benchmark"/case/"tool_cache.json")
            for key,value in raw.items():
                if not key.startswith("GetErrorLogs:") or not isinstance(value,(list,dict)) or not value:
                    continue
                try:
                    args=json.loads(key.split(":",1)[1])
                except ValueError:
                    continue
                service=args.get("service_name")
                if args.get("namespace")=="boutique" and isinstance(service,str) and service:
                    sources.add(service)
            if sources:
                lane="one_service_log_channel" if len(sources)==1 else "multiple_service_log_channels"
                strata[lane].append(case)
        assert all(strata.values())
        picks=[strata[lane][0] for lane in sorted(strata)]
        pair_only=True
    if followups:
        picks=["boutique/codedefect/10","boutique/codedefect/93"]
    if joint:
        old=read(ROOT/LEDGER)
        used={pair[0] for batch in old["batches"] for arm in batch["arms"] for pair in [arm["pair"]]}
        used |= {"boutique/service/25","boutique/service/53","boutique/service/54",
                 "boutique/codedefect/9","boutique/codedefect/24","boutique/codedefect/47",
                 "boutique/codedefect/79","boutique/codedefect/92"}
        lanes={}
        for lane in ("service","codedefect"):
            base=ROOT/"benchmark/boutique"/lane
            fresh_cases=[]
            for candidate in base.iterdir():
                case="boutique/"+lane+"/"+candidate.name
                if not candidate.name.isdigit() or case in used or not (candidate/"tool_cache.json").is_file() or not (candidate/"metadata.json").is_file():
                    continue
                raw=read(candidate/"tool_cache.json")
                # Select before outcomes by recorded opportunity, not cause labels.
                channel="DescribeResource:" if lane=="service" else "ListCodeFiles:"
                if any(k.startswith(channel) and bool(v) for k,v in raw.items()):
                    fresh_cases.append(case)
            lanes[lane]=sorted(fresh_cases,key=lambda case:sha256(("asrs-pair-2026-12-14:"+case).encode()).hexdigest())
        picks=[lane[0] for lane in lanes.values()]
        strata={k:len(v) for k,v in lanes.items()}

    if named_pair:
        from asrs_workload import top_field
        import re
        old=read(ROOT/LEDGER)
        used={arm["pair"][0] for batch in old["batches"] for arm in batch["arms"]}
        used |= {"boutique/service/25","boutique/service/53","boutique/service/54"}
        strata={"named_target_with_native_endpoint_channel":[],"numeric_target_with_native_endpoint_channel":[]}
        base=ROOT/"benchmark/boutique/service"
        for candidate in sorted(base.iterdir()):
            case=f"boutique/service/{candidate.name}"
            if not candidate.name.isdigit() or case in used or not (candidate/"metadata.json").is_file() or not (candidate/"tool_cache.json").is_file():
                continue
            raw=read(candidate/"tool_cache.json")
            endpoints=set()
            for key,value in raw.items():
                if not key.startswith("GetResources:") or not isinstance(value,str):
                    continue
                try: args=json.loads(key.partition(":")[2])
                except ValueError: continue
                name,ns=args.get("name"),args.get("namespace")
                if (args.get("resource_type") in ("endpoint","endpoints","ep")
                        and isinstance(ns,str)
                        and (value.splitlines() or [""])[0].split()==["NAME","ENDPOINTS","AGE"]):
                    # Eligibility uses only recorded channel schema, not empty/nonempty result.
                    if isinstance(name,str):
                        endpoints.add((name,ns))
                    else:
                        for line in value.splitlines()[1:]:
                            fields=line.split()
                            if len(fields)==3:
                                endpoints.add((fields[0],ns))
            channels=set()
            for key,value in raw.items():
                if not key.startswith("DescribeResource:") or not isinstance(value,str):
                    continue
                try: args=json.loads(key.partition(":")[2])
                except ValueError: continue
                name,ns=args.get("name"),args.get("namespace")
                if args.get("resource_type") not in ("service","services","svc") or (name,ns) not in endpoints:
                    continue
                target=top_field(value,"TargetPort") or ""
                if re.fullmatch(r"\d+/(TCP|UDP|SCTP)",target):
                    channels.add("numeric_target_with_native_endpoint_channel")
                if re.fullmatch(r"(?=[a-z0-9-]*[a-z])[a-z0-9-]+/(TCP|UDP|SCTP)",target):
                    channels.add("named_target_with_native_endpoint_channel")
            for lane in sorted(channels):
                strata[lane].append(case)
        lane_rank=lambda case:sha256(("service-route-cdea-holdout-2026-12-14:"+case).encode()).hexdigest()
        named=sorted(strata["named_target_with_native_endpoint_channel"],key=lane_rank)
        numeric=sorted(strata["numeric_target_with_native_endpoint_channel"],key=lane_rank)
        assert named and len(set(named+numeric))>=2
        picks=[named[0],next(c for c in numeric+named if c!=named[0])]
        strata={k:len(v) for k,v in strata.items()}
        pair_only=True

    if positive_pair:
        from named_route_capture_opportunities import current_opportunities
        old=read(ROOT/LEDGER)
        used={arm["pair"][0] for batch in old["batches"] for arm in batch["arms"]}
        opportunities=current_opportunities(used)
        available=opportunities["observed_named_conflict_with_empty_endpoints"]
        assert len(available)>=2
        picks=sorted(available,key=lambda c:sha256(("cloudops-named-route-mechanism-2026-12-14:"+c).encode()).hexdigest())[:2]
        pair_only=True

    if asrs_code_pair:
        from code_review_capture_opportunities import code_scope_opportunities
        old=read(ROOT/LEDGER)
        used={arm["pair"][0] for batch in old["batches"] for arm in batch["arms"]}
        inventory=code_scope_opportunities(used)
        signals=inventory["qualifying_cases"]
        rank=lambda row:sha256(("cloudops-asrs-code-source-effect-2026-12-14:"+row["case"]).encode()).hexdigest()
        typed=sorted((v for v in signals if v["typed"]),key=rank)
        general=sorted((v for v in signals if v["local_log"] and not v["typed"]),key=rank)
        rest=sorted((v for v in signals if v not in typed and v not in general),key=rank)
        priority=typed+general+rest
        assert len(priority)>=2
        one=priority[0]
        second=next(v for v in general+typed+rest if v["case"]!=one["case"])
        picks=[one["case"],second["case"]]
        strata=dict(typed_scoped_effect=len(typed),structured_local_log_effect=len(general),other_scoped_effect=len(rest))

    if asrs_unstarted:
        history=read(ROOT/LEDGER)
        assert len(history["batches"])==10 and history["batches"][-1]["identity"]["run"]=="49319941833"
        picks=["boutique/codedefect/21"]
    out.mkdir(mode=0o700)
    cohort=dict(cases=picks,eligible_count={k:len(v) for k,v in pools.items()},seed=SEED,known_repeats_excluded=sorted(EXCLUDE),
          purpose="prospective_development_not_population_or_label_selected",replacement_after_results=False)
    if fresh:
        cohort["selection_strata"]={k:len(v) for k,v in strata.items()}
        cohort["matched_conditions"]="number_of_nonempty_native_log_channels_only_not_root_cause_labels"
    if joint:
        cohort["selection_strata"]=strata
        cohort["matched_conditions"]="native_service_configuration_or_listed_source_opportunity_no_labels"
    if named_pair:
        cohort["selection_strata"]=strata
        cohort["matched_conditions"]="target_value_syntax_and_native_endpoint_table_contract_not_ground_truth"
        cohort["selected_from_prior_paid_runs"]=False
    if positive_pair:
        cohort["selection_strata"]={"independently_scoped_named_template_contrast_with_empty_native_endpoints":len(available)}
        cohort["total_service_cases_screened"]=opportunities["cases_scanned"]
        cohort["matched_conditions"]="predeclared_native_route_mechanism_observability_not_ground_truth"
        cohort["selected_from_prior_paid_runs"]=False
    if asrs_code_pair:
        cohort["selection_strata"]=strata
        cohort["scanned_without_labels"]=inventory["cases_screened"]
        cohort["matched_conditions"]="independently_bound_app_bounded_source_and_positive_scoped_native_effect_not_ground_truth"
    write(out/"cohort.json",cohort)
    plan=make_plan(ROOT,picks,cohort_digest=sha256((out/"cohort.json").read_bytes()).hexdigest(),
          model="qwen3.8-flash",temperature=0.0,qwen=False,settings=SETTINGS,seed=SEED,
          selected_arms=ARMS[1:] if joint or asrs_code_pair or asrs_unstarted else ARMS[2:] if followups else ARMS[:2] if pair_only else ARMS,stateful_cdea=True,selective_asrs=not pair_only,provider_timeout_seconds=300)
    verify_plan(ROOT,plan)
    write(out/"plan.json",plan)
    print("CONTINUOUS_PLAN "+json.dumps(dict(plan=plan["plan_id"],frozen=plan["code_revision"],cohort=cohort,arms=plan["arms"],provider_calls=0),sort_keys=True))

def stage(plan,dest,workflow,prior):
    import re
    from night_asrs_review_wire import adapt_staged_guard
    from stage_night_joint_guard import isolate_review
    assert re.fullmatch(r"[a-z0-9.-]+\.yml",workflow) and re.fullmatch(r"[a-f0-9]{64}",prior)
    assert re.fullmatch(r"[a-f0-9]{64}",plan["plan_id"]) and re.fullmatch(r"[a-f0-9]{40}",plan["code_revision"])
    cases=sorted(r["case"] for r in plan["assignments"])
    assert len(cases) in (1,2) and len(set(cases))==len(cases) and all(re.fullmatch(r"boutique/[a-z_]+/[0-9]+",c) for c in cases)
    arms=plan["arms"]
    assert arms in (ARMS,ARMS[:2],ARMS[2:],ARMS[1:]) and plan["automatic_retries"]==0
    if arms==ARMS[1:]:
        lanes={c.split("/")[1] for c in cases}
        assert (prior==SIXTH_TERMINAL_PREFIX and lanes=={"service","codedefect"}) or (prior==NINTH_TERMINAL_PREFIX and lanes=={"codedefect"}) or (prior==TENTH_TERMINAL_PREFIX and cases==["boutique/codedefect/21"])
    if arms==ARMS[2:]:
        assert prior in (FOURTH_TERMINAL_PREFIX,FIFTH_TERMINAL_PREFIX) and set(cases)=={"boutique/codedefect/10","boutique/codedefect/93"}
    planned=len(cases)*len(arms)
    if len(cases)==1 and prior!=TENTH_TERMINAL_PREFIX:
        assert cases==["boutique/codedefect/47"] and prior==(SECOND_TERMINAL_PREFIX if arms==ARMS[:2] else FIRST_TERMINAL_PREFIX)
    dest.mkdir(mode=0o700)
    def source(name): return (SOURCE/name).read_text()
    def save(name,s): (dest/name).write_text(s)
    s=source("route_cdea_live_guard.py")
    s=fix(s,'"090682ed711677a07c7eb65609395ad97ef978e8"',repr(plan["code_revision"]))
    s=fix(s,'"1bb7ca6c56c7ec546d2f179db7a9b6cc7078082e83968df2e9b591300d6fe0ec"',repr(plan["plan_id"]))
    s=fix(s,'"research/rca-cdea-evidence-handles"',repr(BRANCH))
    s=fix(s,'["boutique/service/53","boutique/service/54"]',repr(cases))
    s=fix(s,"{PLAN}.json",Path(LEDGER).name)
    s=isolate_review(s)
    s=fix(s,'plan.get("arms")!=["native_cdea","native_cdea_asrs"]','plan.get("arms")!='+repr(arms))
    s=fix(s,'plan.get("arm_flags")!={"native_cdea":{"cdea":True,"asrs":False},"native_cdea_asrs":{"cdea":True,"asrs":True}}',
          'plan.get("arm_flags")!='+repr(plan["arm_flags"]))
    if arms==ARMS[:2]:
        s=fix(s,'or not plan.get("selective_asrs")','or plan.get("selective_asrs")')
    s=adapt_staged_guard(s)
    from continuous_closed_prefix import add_gate_telemetry
    s=add_gate_telemetry(s)
    from continuous_cas_wire import adapt
    s=adapt(s)
    save("continuous_cas_wire.py",source("continuous_cas_wire.py"))
    save("route_cdea_live_guard.py",s)
    save("night_asrs_review_wire.py",source("night_asrs_review_wire.py"))
    s=source("night_journal.py")
    s=fix(s,'EXPIRES = "2026-12-14T04:00:00Z"','EXPIRES = '+repr(WINDOW))
    s=fix(s,'END = int(datetime(2026,12,14,4,tzinfo=timezone.utc).timestamp())','END = float("inf")')
    s=fix(s,'START = int(datetime(2026,12,13,20,39,tzinfo=timezone.utc).timestamp())','START = 1797249187')
    s=fix(s,'night-20261214-0400.json',Path(LEDGER).name)
    if prior in (FIRST_TERMINAL_PREFIX,SECOND_TERMINAL_PREFIX,THIRD_TERMINAL_PREFIX,FOURTH_TERMINAL_PREFIX,FIFTH_TERMINAL_PREFIX,SIXTH_TERMINAL_PREFIX,SEVENTH_TERMINAL_PREFIX,EIGHTH_TERMINAL_PREFIX,NINTH_TERMINAL_PREFIX,TENTH_TERMINAL_PREFIX):
        s=fix(s,'    batches = document["batches"]','    from continuous_closed_prefix import prior_closed\n    batches = document["batches"]')
        s=fix(s,'len(arms) != who["expected_arms"] or any(a["state"] != "complete" for a in arms))):',
            '(len(arms) != who["expected_arms"] or any(a["state"] != "complete" for a in arms))\n'
            '                    and not prior_closed(batch, batches[:i+1], plan))):')
        save("continuous_closed_prefix.py",source("continuous_closed_prefix.py"))
    save("night_journal.py",s)
    save("night_anchor.py","PRIOR = "+repr(prior)+"\n")
    s=source("route_cdea_authorized_live.py")
    s=fix(s,"from route_cdea_live_reporting import summarize",
          "from route_cdea_live_reporting import summarize\nfrom night_journal import SharedStore, NightLedger, CAP, room\nfrom night_anchor import PRIOR")
    s=fix(s,"LIMIT = 5_000_000","LIMIT = CAP")
    s=fix(s,"rca-cdea-route-paired-authorized.yml",workflow)
    s=fix(s,'if GitHubCAS(client).read()!=(0,None):\n            raise Denied("An execution claim already exists; do not launch")',
          "SharedStore(GitHubCAS(client), PRIOR).ready()")
    s=fix(s,"ledger=Ledger(GitHubCAS(github),plan,limit=LIMIT","ledger=NightLedger(SharedStore(GitHubCAS(github), PRIOR),plan,limit=LIMIT")
    s=fix(s,'"cap":LIMIT,"planned":4','"cap":LIMIT,"planned":'+str(planned))
    s=fix(s,'complete=(executed==4)','complete=(executed=='+str(planned)+')')
    s=fix(s,'if budget["plan_id"]!=PLAN',
        'if budget["night_total"]!=budget["night_prior"]+budget["conservative_tokens"] or budget["night_total"]>LIMIT:\n'
        '        raise Denied("Cumulative accounting differs from durable journal")\n    if budget["plan_id"]!=PLAN')
    s=fix(s,"        response.raise_for_status()",
        '        if response.status_code!=200:\n'
        '            print(json.dumps(dict(provider_http_status=response.status_code,billing_unknown=True)),flush=True)\n'
        '            raise Denied("Provider returned non-200")')
    save("route_cdea_authorized_live.py",s)
    s=source("route_cdea_live_reporting.py")
    s=fix(s,'ARMS=("native_baseline","native_cdea")','ARMS='+repr(tuple(arms)))
    s=fix(s,'len(expected)!=4','len(expected)!='+str(planned))
    s=fix(s,'len(plan["assignments"])!=2','len(plan["assignments"])!='+str(len(cases)))
    s=fix(s,'return dict(plan_id=plan["plan_id"],planned=4','return dict(plan_id=plan["plan_id"],planned='+str(planned))
    s=fix(s,'    paired={}\n    table=[]','    paired={}\n    joint={}\n    table=[]')
    s=fix(s,'        if all(r["state"] in ("correct","incorrect") for r in pair.values()):',
          '        if all(pair[a]["state"] in ("correct","incorrect") for a in ARMS[:2]):')
    s=fix(s,'            delta=pair["native_cdea"]["official_metrics"]["JRA"]-pair["native_baseline"]["official_metrics"]["JRA"]',
          '            delta=pair[ARMS[1]]["official_metrics"]["JRA"]-pair[ARMS[0]]["official_metrics"]["JRA"]')
    s=fix(s,'    arm_summary={}',
        '        if all(a in pair and pair[a]["state"] in ("correct","incorrect") for a in ("native_cdea","native_cdea_asrs")):\n'
        '            delta=pair["native_cdea_asrs"]["official_metrics"]["JRA"]-pair["native_cdea"]["official_metrics"]["JRA"]\n'
        '            joint[case]="gain" if delta==1 else "loss" if delta==-1 else "same"\n    arm_summary={}')
    s=fix(s,'paired_cases=paired,case_statuses=table','paired_cases=paired,combined_vs_cdea=joint,case_statuses=table')
    s=fix(s,"planned=2,known=known","planned="+str(len(cases))+",known=known")
    s=fix(s,"(2-known)","("+str(len(cases))+"-known)")
    s=fix(s,"bound_denominator=2","bound_denominator="+str(len(cases)))
    save("route_cdea_live_reporting.py",s)
    s=source("route_cdea_guard_preflight.py")
    for a,b in [
        ('summarized["planned"]==4','summarized["planned"]=='+str(planned)),('pending==4-i-1','pending=='+str(planned)+'-i-1'),
        ('delivered=4 if','delivered='+str(planned)+' if'),('assert len(ordered)==4','assert len(ordered)=='+str(planned)),
        ('len(summarized["case_statuses"])==2','len(summarized["case_statuses"])=='+str(len(cases))),
        ('for arm in ("native_baseline","native_cdea"):','for arm in '+repr(tuple(arms))+':'),
        ('all_four["native_workers"]==4','all_four["native_workers"]=='+str(planned)),
        ('row["status"]=="accept"','row["status"]==("abstain" if arm=="native_cdea_asrs" else "accept")')]:
        s=fix(s,a,b)
    assert s.count("{PLAN}.json")==2
    s=s.replace("{PLAN}.json",Path(LEDGER).name)
    s=fix(s,"import argparse","import argparse\nfrom continuous_cas_wire import blob_sha")
    s=fix(s,"def get(self,url,*,params):","def get(self,url,*,params,headers):")
    s=fix(s,'sha=f"{self.version:040x}"','sha=blob_sha(self.body)')
    s=fix(s,'f"{self.version:040x}"','blob_sha(self.body)')
    s=fix(s,'return SimpleNamespace(status_code=201 if create else 200)',
          'return SimpleNamespace(status_code=201 if create else 200,json=lambda:{"content":{"sha":blob_sha(self.body)}})')
    s=fix(s,'assert store.read()[0]==f"{5:040x}"','assert repo.version==5 and store.read()[0]==blob_sha(repo.body)')
    save("route_cdea_guard_preflight.py",s)

def shared_proof(plan,staged,out,prior=PREFIX):
    sys.path.insert(0,str(staged))
    from route_cdea_live_guard import Denied, FixtureCAS, RESERVE, digest
    from night_journal import CAP, EXPIRES, PATH, NightLedger, SharedStore, audit
    from night_asrs_review_wire import normalize
    from route_cdea_guard_preflight import reply_fixture
    class Store(FixtureCAS):
        url="fixture/contents/"+PATH
    def expect_denial(call):
        try: call()
        except Denied: return
        raise AssertionError("Expected guard denial")
    doc=lambda batches: dict(version=1,limit=CAP,expires=EXPIRES,batches=batches)
    empty=Store()
    expect_denial(lambda:SharedStore(empty,prior).ready())
    historical=[]
    if prior!=PREFIX:
        raise ValueError("Use first-batch proof snapshot")
    fixture=Store()
    fixture.save(0,doc(historical))
    shared=SharedStore(fixture,prior)
    shared.ready()
    ledger=NightLedger(shared,plan,limit=CAP,run="1",attempt=1)
    ledger.claim()
    expect_denial(lambda:NightLedger(SharedStore(fixture,prior),plan,limit=CAP,run="2",attempt=1).claim())
    index=ledger.begin(ledger.order[0])
    request=dict(model="qwen3.8-flash",max_tokens=4096,temperature=0,messages=[dict(role="user",content="offline")])
    def lost(_):
        _,state=fixture.read()
        assert state["batches"][-1]["rows"][-1]["charge"]==RESERVE
        raise Denied("Offline simulated provider response lost")
    expect_denial(lambda: ledger.account(index,request,lost,retry_count="0"))
    expect_denial(lambda: ledger.account(index,request,lambda _:reply_fixture(),retry_count="0"))
    assert ledger.summary()["night_total"]==RESERVE
    historical=[dict(identity=dict(plan="a"*64,run="42",limit=CAP,attempt=1,expected_arms=1),
                 arms=[dict(pair=["fixture","fixture"],state="complete")],rows=[
                 dict(arm=0,charge=RESERVE,settled=True) for _ in range((CAP-1)//RESERVE)]+
                 [dict(arm=0,charge=(CAP-1)%RESERVE,settled=True)])]
    fixture2=Store()
    fixture2.save(0,doc(historical))
    expect_denial(lambda:SharedStore(fixture2,digest(historical)).ready())
    assert normalize(dict(max_completion_tokens=16384,response_format={"type":"json_object"}),"native_cdea_asrs")["max_tokens"]==16384
    result=dict(provider_calls=0,cap=CAP,no_implicit_bootstrap=True,duplicate_claim_denied=True,
        prior_near_cap_blocks=True,uncertain_charge_retained=True,shared_path=PATH,plan=plan["plan_id"])
    write(out,result)
    print("CONTINUOUS_CAP_PROOF "+json.dumps(result,sort_keys=True))

if __name__=="__main__":
    mode=sys.argv[1]
    if mode in ("plan","resume-plan","remaining-pair-plan","fresh-plan","followup-plan","joint-plan","named-pair-plan","positive-named-pair-plan","asrs-code-pair-plan","asrs-unstarted-plan"):
        make(Path(sys.argv[2]),single_code=mode=="resume-plan",pair_only=mode=="remaining-pair-plan",fresh=mode=="fresh-plan",followups=mode=="followup-plan",joint=mode=="joint-plan",named_pair=mode=="named-pair-plan",positive_pair=mode=="positive-named-pair-plan",asrs_code_pair=mode=="asrs-code-pair-plan",asrs_unstarted=mode=="asrs-unstarted-plan")
    elif mode in ("resume-proof","remaining-pair-proof","fresh-proof","joint-proof","named-pair-proof","positive-named-pair-proof","asrs-code-pair-proof","asrs-unstarted-proof"):
        sys.path.insert(0,str(Path(sys.argv[3]).resolve()))
        from continuous_closed_prefix import verify,verify_remaining,verify_fresh,verify_joint,verify_named_pair,verify_positive_named_pair,verify_asrs_code_pair,verify_asrs_unstarted_code
        check={"resume-proof":verify,"remaining-pair-proof":verify_remaining,"fresh-proof":verify_fresh,"joint-proof":verify_joint,"named-pair-proof":verify_named_pair,"positive-named-pair-proof":verify_positive_named_pair,"asrs-code-pair-proof":verify_asrs_code_pair,"asrs-unstarted-proof":verify_asrs_unstarted_code}[mode]
        check(read(Path(sys.argv[2])),read(Path(sys.argv[4])),Path(sys.argv[5]))
    elif mode=="stage": stage(read(Path(sys.argv[2])),Path(sys.argv[3]),sys.argv[4],sys.argv[5])
    elif mode=="proof": shared_proof(read(Path(sys.argv[2])),Path(sys.argv[3]).resolve(),Path(sys.argv[4]))
    else: raise SystemExit("Unknown offline preflight mode")
