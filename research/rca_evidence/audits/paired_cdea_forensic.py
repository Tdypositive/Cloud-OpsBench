"""Label-separated, no-network forensic audit of the six frozen paired runs."""
from hashlib import sha256
import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from native_main_experiment import ROOT, arm_path, arm_record, score, verify_plan
from paired_cdea_execution_guard import FROZEN, PLAN, freeze_identity
from run_development import write

ENCRYPTED="0b74954ba9c9f30d4d7c6ee50b2552fb6cc24b8230d13bb13def6e2860f0b8d6"
TOOLSET=set("GetAlerts GetResources DescribeResource GetClusterConfiguration GetAppYAML GetErrorLogs GetRecentLogs GetServiceDependencies CheckNodeServiceStatus CheckServiceConnectivity ListCodeFiles GetSourceCode GetPodLogs GetPodMetrics GetNodeMetrics GetEvents GetServiceMetrics GetTrace GetTraces GetApplicationLogs GetNodes GetMetrics ReuseObservation GetK8sEvents SelectSymptom SelectSymptomBranch Submit".split())
APPSET=set("adservice cartservice checkoutservice currencyservice emailservice frontend loadgenerator paymentservice productcatalogservice recommendationservice redis-cart shippingservice shoppingassistantservice".split())
CAUSES=set("""node_cordon_mismatch node_selector_mismatch taint_toleration_mismatch cpu_capacity_mismatch memory_capacity_mismatch node_affinity_mismatch pod_anti_affinity_conflict resource_quota_exceeded quota_exceeded pod_quota_exceeded cpu_quota_exceeded memory_quota_exceeded limit_range_violation missing_service_account service_account_not_found invalid_service_account pod_security_violation image_pull_error image_pull_backoff image_not_found image_tag_error invalid_image_name image_registry_auth_failure missing_image_pull_secret image_pull_secret_missing registry_auth_failure image_pull_policy_mismatch missing_configmap missing_secret container_config_error crash_loop_backoff oom_killed liveness_probe_failed readiness_probe_failed rolling_update_stalled replicas_zero service_selector_mismatch network_policy_denied network_connectivity fault_injection code_bug disk_pressure node_not_ready insufficient_cpu insufficient_memory""".split())
KNOWN_VALUES={
 "status":set("observed error unavailable unknown supported refuted conflict accept no_admitted_read read execution_limit rejected received missing no_action empty unparsable native_unparsed valid invalid absent syntax_invalid not_requested".split()),
 "role":set("candidate_test candidate_competition conditional_comparison direct_discriminator component_discovery service_workload_discovery performance_workload_discovery semantic_comparison_input question_completion validator_probe dependency_discovery typed_observation_dependency_acquisition prerequisite_context local_link_test".split()),
 "kind":set("direct_discriminator prerequisite_context semantic_comparison_input unknown identity_binding coverage_only".split()),
 "mode":set("initial monitor material_offer conditional_offer pause_unchanged ordinary yield".split()),
 "delta":set("repeat unavailable conflict_present mechanism_link_or_exclusion_changed object_binding_changed local_scope_changed diagnostic_relation_changed comparison_input_changed source_coverage_changed no_evidence_progress fresh_observation candidate_or_relation_change receipt_bound_conflict receipt_bound_local_contrast receipt_bound_key_verdict receipt_bound_object_verdict other_verdict_or_contrast_change comparison_input_change no_tracked_diagnostic_effect".split()),
 "scope":set("semantic_comparison_input_not_causal_proof conditional_scoped_comparison_input_not_causal_proof validator_observation_read_not_proof admitted_scoped_observation_not_causal_proof".split()),
 "trigger":set("investigation_stall selected_comparison_batch_continuation missing_independent_effect_channel independent_effect_before_source typed_observation_dependency_acquisition reused_comparison_receipt completed_source_resource_comparison after_native_observation new_native_observation revalidated_bound_source_after_effect nominal_validated_acquisition native_investigation_progress ordinary_acquisition post_native_progress automatic_after_native".split()),
 "reason":set("single_pending_pod_not_bound pod_observation_unverified pending_pod_state_or_owner_unverified replicaset_application_binding_failed node_inventory_and_scheduler_event_not_consistent node_readiness_not_verified effective_pod_restrictions_unverified unrecognized_node_taints cordon_event_count_not_corroborated effective_pod_affinity_not_independently_observed joint_or_ambiguous_placement_blockers application_not_bound new_bound_object_finding tracked_comparison_input_changed ordinary_reassessment_after_yield soft_yield_blocked_by_conflict_or_unavailable no_open_reachable_branch nominal_planning_limit no_material_recovery_goal no_reachable_recovery_batch".split()),
}
SCHED_PATTERNS={
 "node_cordon_mismatch":r"cordon|unschedulable\s+(?:worker|node)|node_cordon_mismatch",
 "node_selector_mismatch":r"node[-_ ]?selector|node label mismatch|selector mismatch",
 "taint_toleration_mismatch":r"taint|toleration",
 "cpu_capacity_mismatch":r"insufficient\s+cpu|cpu\s+(?:capacity|shortage|request)|cpu_capacity_mismatch",
 "memory_capacity_mismatch":r"insufficient\s+memory|memory\s+(?:capacity|shortage|request)|memory_capacity_mismatch",
 "node_affinity_mismatch":r"(?<!anti[-_ ])node[-_ ]?affinity|node_affinity_mismatch",
 "pod_anti_affinity_conflict":r"pod[-_ ]?anti[-_ ]?affinity|pod_anti_affinity_conflict",
}


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def clean(v,group):
    return v if isinstance(v,str) and v in KNOWN_VALUES[group] else "other" if v else None


def norm_cause(raw):
    if not isinstance(raw,str):
        return None
    normalized=re.sub(r"[^a-z0-9]+","_",raw.strip().lower()).strip("_")
    return normalized if normalized in CAUSES else "other_canonical_type"


def norm_object(raw):
    if not isinstance(raw,str):
        return None
    typ,_,name=raw.partition("/")
    if typ=="app" and name.lower() in APPSET:
        return "app/"+name.lower()
    return typ+"/other" if typ in ("app","pod","node","namespace","component") else "other_object"


def candidate(raw):
    if not isinstance(raw,str):
        return None
    h,op,obj=raw.partition("@")
    return [norm_cause(h),norm_object(obj) if op else None]


def ranks(items):
    return [dict(rank=x.get("rank"),cause=norm_cause(x.get("root_cause")),object=norm_object(x.get("fault_object")))
            for x in items]


def tool_name(raw):
    return raw if raw in TOOLSET else "other" if raw else None


def scope(args):
    args=args if isinstance(args,dict) else {}
    kind=args.get("resource_type")
    return dict(resource=kind if kind in ("pod","pods","deployment","deployments","replicaset","replicasets","node","nodes","resourcequota","resourcequotas","serviceaccount","serviceaccounts","services","events","secrets") else "other" if kind else None,
        app=norm_object("app/"+args["app_name"]) if isinstance(args.get("app_name"),str) else None,
        scoped_name=bool(args.get("name")),namespace_bound=bool(args.get("namespace")),selector_bound=bool(args.get("label_selector")))


def refs(xs):
    return [x for x in (xs or []) if type(x) is int]


def effect_row(row):
    return dict(change=candidate(row.get("candidate")),axis=row.get("condition") if row.get("condition") in {"B","M","L","X"} else None,
                before=clean(row.get("before"),"status"),after=clean(row.get("after"),"status"),refs=refs(row.get("refs")))


def file_verification(base):
    sealed=base/"sealed/replay-complete.gpg"
    audit=read(base/"sealed/archive-report.json")
    assert audit["completed"]["encrypted"] and audit["completed"]["complete_arms"]==audit["completed"]["planned_arms"]==6
    assert audit["completed"]["missing_arms"]==0 and digest(sealed)==audit["completed"]["archive_sha256"]==ENCRYPTED
    password=os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE","")
    assert len(password)>=16 and "\n" not in password and "\r" not in password
    runs=base/"runs"
    runs.mkdir(exist_ok=False,mode=0o700)
    with TemporaryDirectory(dir=base) as tmp:
        plain=Path(tmp)/"private.tar.gz"
        subprocess.run(["gpg","--homedir",tmp,"--batch","--no-tty","--pinentry-mode","loopback",
                        "--passphrase-fd","0","--output",str(plain),"--decrypt",str(sealed)],
            input=(password+"\n").encode(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
        with tarfile.open(plain,"r:gz") as tar:
            entries=tar.getmembers()
            assert len({p.name for p in entries})==len(entries) and sum(p.size for p in entries)<100_000_000
            for entry in entries:
                p=PurePosixPath(entry.name)
                assert entry.isfile() and not p.is_absolute() and ".." not in p.parts
                dest=runs/entry.name
                dest.parent.mkdir(parents=True,exist_ok=True)
                with dest.open("xb") as out:
                    out.write(tar.extractfile(entry).read())
    m=read(runs/"archive-manifest.json")
    found={p.relative_to(runs).as_posix():digest(p) for p in runs.rglob("*")
           if p.is_file() and p.name!="archive-manifest.json"}
    assert found==m["sha256"] and m["planned_arms"]==m["complete_arms"]==6 and not m["missing"]
    assert (runs/"plan.json").read_bytes()==(base/"frozen/plan.json").read_bytes()
    plan=verify_plan(ROOT,read(runs/"plan.json"))
    assert len(freeze_identity(plan))==6
    return runs,plan,len(found)


def privacy_guard(*,blind):
    label_root=ROOT/"process-label"
    def guard(event,args):
        if event in ("socket.connect","socket.getaddrinfo","socket.sendto"):
            raise RuntimeError("Audit prohibits external network")
        if blind and event=="open" and isinstance(args[0],(str,bytes,os.PathLike)):
            name=Path(os.fsdecode(args[0])).resolve()
            if name==label_root or name.is_relative_to(label_root):
                raise RuntimeError("Reference labels prohibited in blind stage")
    sys.addaudithook(guard)


def automatic_receipts(prompt):
    marker="## Recorded CDEA automatic observations\n"
    if marker not in prompt:
        return []
    rows,_=json.JSONDecoder().raw_decode(prompt.split(marker,1)[1])
    return rows


def entry_from_native(step):
    from observation_helpers import response_status
    raw=step.get("observation") or ""
    return dict(step=step["step_id"],tool=step.get("action_name"),args=step.get("action_input") or {},
                error=step.get("error"),status="error" if step.get("error") else response_status(step.get("observation")),
                observation_sha256=sha256(raw.encode()).hexdigest(),raw=raw)


def load_rows(path,trace,is_cdea):
    if not is_cdea:
        return [entry_from_native(s) for s in trace["steps"] if s.get("action_type")=="tool"]
    entries=read(path/"ledger.json")
    raw=read(path/"observations.json")
    return [dict(e, raw=o["observation"]) for e,o in zip(entries,raw,strict=True)]


def wire(e):
    return (e["tool"],json.dumps(e["args"],ensure_ascii=False,sort_keys=True,separators=(",",":")))


def sched_state(ledger,app):
    from asrs_scheduling import CAUSES as schedule_causes, scheduling_conditions
    answers={}
    for h in sorted(schedule_causes):
        c,info=scheduling_conditions(ledger,dict(root_cause=h,fault_object=app))
        def row(f):
            return dict(v=f.verdict.value,source=sorted(f.positive|f.negative|f.source_conflicts))
        answers[h]=dict(B=row(c.binding),M=row(c.mechanism),L=row(c.linkage),X=row(c.exclusion),
            event_counts={k:v for k,v in info.get("event_counts",{}).items() if k in schedule_causes and type(v) is int},
            derived_linked=[k for k in info.get("locally_linked_mechanisms",[]) if k in schedule_causes],
            blockers={k:len(v) for k,v in info.get("blocked_nodes",{}).items() if k in schedule_causes},
            captured_nodes=len(info.get("placement_domain",{}).get("nodes",[])),
            remaining_nodes=len(info.get("non_cordoned_nodes",[])),
            unknown_event_clause_count=len(info.get("unclassified_restrictions",[])),
            counterwitness=bool(info.get("capture_counterwitness")),
            unknown_reason=clean(info.get("reason") or info.get("link_limit"),"reason"),
            offered=[dict(tool=tool_name(o["tool"]),scope=scope(o["arguments"]),basis=o.get("basis"),
                          typed_kind=clean((o.get("cdea_read_capability") or {}).get("kind"),"kind"))
                     for o in info.get("next_checks",[])],
            raw_offers=info.get("next_checks",[]))
    return answers


def construct_step(e):
    return SimpleNamespace(step_id=e["step"],action_type="tool",action_name=e["tool"],
                           action_input=e["args"],observation=e["raw"],error=e["error"])


def scoped_offline_checks(ledger,before,registry,executor):
    """Probe only the pinned snapshot backend with already-derived validator offers."""
    from cdea_actions import validated_arguments
    out={}
    for h,v in before.items():
        for o in v["raw_offers"]:
            t=o["tool"]
            if t not in ("GetAppYAML","GetClusterConfiguration","DescribeResource","GetResources"):
                continue
            args=validated_arguments(t,o["arguments"],registry,ledger.namespace)
            if args is None:
                continue
            key=(t,json.dumps(args,sort_keys=True))
            if key not in out:
                result=executor.execute(t,args)
                from observation_helpers import response_status
                status="error" if result.get("error") else response_status(result.get("observation"))
                out[key]=dict(tool=t,scope=scope(args),allowed_at_prefix=True,response_status=clean(status,"status"),
                              related_causes=[],replay_raw_return=result.get("observation"),
                              replay_raw_error=result.get("error"),wire_args=args)
            out[key]["related_causes"].append(h)
    return list(out.values())


def sparse_state(state):
    return {h:{k:v[k] for k in ("B","M","L","X","unknown_reason","counterwitness")}
            for h,v in state.items()}


def scheduler_analysis(case,app,entries,workload,shadow):
    """Re-evaluate exact receipt prefixes, then allowed branch-local local tools."""
    from native_baseline import native_module
    from evidence_ledger import EvidenceLedger
    native=native_module(ROOT)
    _,category,_=case.split("/")
    registry=native.build_tool_registry(native.create_k8s_tools(str(ROOT/"benchmark"/case),
                         system=native.TOOL_SYSTEM["boutique"],fault_category=category))
    executor=native.ToolExecutor(registry)
    ledger=EvidenceLedger(native.DEFAULT_NAMESPACE["boutique"])
    timeline=[]
    for e in entries:
        before=sched_state(ledger,app)
        candidate_options=[]
        if e["step"]<0:
            for offer in scoped_offline_checks(ledger,before,registry,executor):
                result=offer.pop("replay_raw_return")
                error=offer.pop("replay_raw_error")
                args=offer.pop("wire_args")
                calced=EvidenceLedger(ledger.namespace)
                for old in ledger.steps:
                    calced.append(old)
                calced.append(SimpleNamespace(step_id=-10000,action_type="tool",
                    action_name=offer["tool"],action_input=args,observation=result,error=error))
                new=sched_state(calced,app)
                axes=[dict(h=h,axis=k,before=before[h][k]["v"],after=new[h][k]["v"])
                       for h in before for k in ("B","M","L","X") if before[h][k]["v"]!=new[h][k]["v"]]
                offer.update(matches_actual_wire=offer["tool"]==e["tool"] and args==e["args"],
                         matches_actual_bytes=isinstance(result,str) and sha256(result.encode()).hexdigest()==e["observation_sha256"],
                         deterministic_changes=axes)
                candidate_options.append(offer)
        ledger.append(construct_step(e))
        after=sched_state(ledger,app)
        phases=[dict(h=h,axis=k,before=before[h][k]["v"],after=after[h][k]["v"],refs=after[h][k]["source"])
                for h in before for k in ("B","M","L","X") if before[h][k]["v"]!=after[h][k]["v"]]
        timeline.append(dict(ref=e["step"],tool=tool_name(e["tool"]),changes=phases,
            event_counts=next((x["event_counts"] for x in after.values() if x["event_counts"]),{}),
            captured_nodes=max(x["captured_nodes"] for x in after.values()),
            legal_validator_tools_after={h:z["offered"] for h,z in after.items() if z["offered"]},
            counterfactual_at_exact_prefix=candidate_options))
    full=sched_state(ledger,app)
    # Inspect a single admissible action from the exact final historical
    # receipt prefix. No labels, new prompt, provider, or alternate trajectory.
    from asrs_scheduling import observed_rows,same_read
    from cdea_actions import select_check,validated_arguments
    from observation_helpers import cluster_snapshot
    from placement_observations import deployment_affinity,match_requirement
    readbacks=[]
    infos=full.get("node_affinity_mismatch",{})
    options=infos.get("raw_offers",[])
    choice,admitted=select_check(options,ledger,registry)
    for o in admitted:
        t=o["tool"]
        if t!="DescribeResource" or o["arguments"].get("resource_type") not in ("deployment","deployments"):
            continue
        args=validated_arguments(t,o["arguments"],registry,ledger.namespace)
        r=executor.execute(t,args)
        from observation_helpers import response_status
        before=sparse_state(full)
        branch=EvidenceLedger(ledger.namespace)
        for s in ledger.steps:
            branch.append(s)
        branch.append(SimpleNamespace(step_id=-10000,action_type="tool",action_name=t,action_input=args,
                                      error=r.get("error"),observation=r.get("observation")))
        after=sched_state(branch,app)
        readbacks.append(dict(tool=t,candidate="node_affinity_mismatch",scope=scope(args),basis=o["basis"],
            status="error" if r.get("error") else response_status(r.get("observation")),
            before=before["node_affinity_mismatch"],after=sparse_state(after)["node_affinity_mismatch"],
            compared_cordon_after=sparse_state(after)["node_cordon_mismatch"],
            corroborated_affinity_blockers=after["node_affinity_mismatch"]["blockers"].get("node_affinity_mismatch"),
            corroborated_cordon_blockers=after["node_cordon_mismatch"]["blockers"].get("node_cordon_mismatch")))
    # Compute template match counts independently on the whole captured
    # domain, not just the scheduler event's declared blocker categories.
    captured=observed_rows(ledger)
    _,node_data=same_read([(e["step"],raw) for e,raw in captured if e["tool"]=="GetClusterConfiguration"])
    _,workload_yaml=same_read([(e["step"],raw) for e,raw in captured if e["tool"]=="GetAppYAML" and e["args"].get("app_name")==app[4:]])
    nodes=cluster_snapshot(node_data) if node_data else None
    terms=deployment_affinity(workload_yaml,ledger.namespace,app[4:]) if workload_yaml else None
    matrix={}
    if nodes and isinstance(terms,list) and terms:
        cl=[x.get("matchExpressions") for x in terms if isinstance(x,dict) and not x.get("matchFields")]
        if len(terms)==len(cl) and all(isinstance(x,list) and x for x in cl):
            matches=[n for n in nodes["nodes"] if any(all(match_requirement(n["labels"],rule)
                                                      for rule in term) for term in cl)]
            matrix=dict(captured_nodes=nodes["count"],template_matching_node_count=len(matches),
                        selector_cordon_not_inferred_from_event=True,
                        scope="template_and_captured_labels_not_effective_pod_or_attempt")
    return dict(final_admissible_readback=readbacks, template_label_matrix=matrix,per_receipt=timeline,terminal={h:{k:v for k,v in x.items() if k!="raw_offers"} for h,x in full.items()})


def audit_one(plan,runs,case,arm):
    where=arm_path(runs,case,arm)
    trace,result,executed=[read(where/name) for name in ("trace.json","result.json","execution.json")]
    verified=arm_record(where,case,arm,plan)
    assert verified and verified["status"]=="accept"
    predictions=ranks(result["predictions"])
    calls=[json.loads(x) for x in (where/"model.jsonl").read_text().splitlines()]
    assert len(calls)==len(trace["steps"])==verified["model_calls"]
    assert executed["asrs"] is False
    is_cdea=arm=="native_cdea"
    timeline=[]
    entries=load_rows(where,trace,is_cdea)
    shadow=result.get("online_evidence",{}).get("semantic_shadow",{}).get("frames",[])
    state=result.get("online_evidence",{})
    acts={r["ref"]:r for r in state.get("state",{}).get("A",[])}
    bound={r["read"]["receipt"]["step"]:r for r in read(where/"advice.json")
           if (r.get("read") or {}).get("receipt")} if is_cdea else {}
    def key(r):
        return (r["ref"],r["tool"],r["arguments"],sha256(r["observation"].encode()).hexdigest())
    captured={(e["step"],e["tool"],json.dumps(e["args"],sort_keys=True),e["observation_sha256"])
              for e in entries}
    step_exposure={}
    projection_by_round={i:f for i,f in enumerate(state.get("frames",[]),1)}
    proposals_by_round={f["step"]:f.get("proposals",[]) for f in shadow}
    for s,j in zip(trace["steps"],calls,strict=True):
        step=s["step_id"]
        p=j["prompt"]
        assert j["round"]==step and sha256(p.encode()).hexdigest()==j["prompt_sha256"]
        for pauto in automatic_receipts(p):
            ref,tool,args,h=key(pauto)
            assert ref<0 and (ref,tool,json.dumps(args,sort_keys=True),h) in captured
            step_exposure.setdefault(ref,[]).append(step)
        data=dict(round=step,action=tool_name(s.get("action_name")),category=s.get("action_type") if s.get("action_type") in {"tool","submit","internal","skill"} else "other",
                  scope=scope(s.get("action_input")),error=bool(s.get("error")),
                  projection_mode=clean(projection_by_round.get(step,{}).get("mode"),"mode"),
                  typed_material_frontier_header="## CDEA current investigation options\n" in p,
                  structured_proposal_candidates=[candidate(x["candidate"]) for x in proposals_by_round.get(step,[])],
                  local_mechanism_comparison_present="## CDEA local mechanism evidence comparison\n" in p,
                  stable_linkage_or_scope_limit_present=("effective_pod_affinity_not_independently_observed" in p
                    or "joint_or_ambiguous_placement_blockers" in p),
                  exact_pending_active_deployment_in_cdea_projection=("DescribeResource" in projection_by_round.get(step,{}).get("projection","")
                    and bool(re.search(r'"resource_type"\s*:\s*"deployments?"',projection_by_round.get(step,{}).get("projection","")))
                    and bool(re.search(r'"name"\s*:\s*'+re.escape(json.dumps(result["predictions"][0]["fault_object"].partition("/")[-1])),
                                       projection_by_round.get(step,{}).get("projection","")))),
                  native_trace_prompt_equals_journal=s.get("prompt")==p,typed_projection=("CDEA" in p and "typed_candidate_sets" in p),
                  mechanism_mentions=[])
        if case.endswith("/scheduling/66"):
            apparent=s.get("thought") or j.get("text") or ""
            data["mechanism_mentions"]=[h for h,rx in SCHED_PATTERNS.items() if re.search(rx,apparent,re.I)]
        timeline.append(data)
    profiles=[]
    for e in entries:
        ref=e["step"]
        base=dict(ref=ref,tool=tool_name(e["tool"]),scope=scope(e["args"]),status=clean(e["status"],"status"),
                  duplicate_wire_earlier=any(wire(x)==wire(e) for x in entries[:entries.index(e)]),
                  duplicate_bytes_earlier=any(x["observation_sha256"]==e["observation_sha256"] for x in entries[:entries.index(e)]))
        if ref<0:
            action=acts[ref]
            note=bound[ref]
            decision=note.get("decision") or {}
            selected=note.get("selected_basis") or {}
            observed=note.get("candidate_read_outcome") or {}
            frame_refs=[f["step"] for f in shadow if ref in f["visible_refs"]]
            use=[r["step"] for r in state.get("semantic_use",[]) if ref in r["cited_cdea_refs"]]
            delta=action["effect"]
            base.update(origin="automatic",trigger=clean(note.get("trigger"),"trigger"),basis_refs=refs(selected.get("basis_refs")),
                source_step=note.get("source_step") if type(note.get("source_step")) is int else None,
                scope_role=clean(selected.get("role"),"role"),scope_label=clean(note.get("acquisition_scope"),"scope"),
                declared_conditions=[k for k in selected.get("declared_tests",[]) if k in {"B","M","L","X"}],
                declared_obligations=[[candidate(x["candidate"]),x["condition"]] for x in selected.get("candidate_obligations",[])],
                declared_kind=[clean(k,"kind") for k in selected.get("cdea_read_capability_kinds",[])],
                alternative_action_count=len(decision.get("nominal_plans",[])),
                link_priority_changed=bool((decision.get("local_link_test_priority") or {}).get("priority_changed_selection")),
                typed_priority_changed=bool((decision.get("candidate_value_priority") or {}).get("changed")),
                selected_batch_size=len(decision.get("nominal_completion",[])),
                declared_ml_effect=observed.get("receipt_bound_declared_ml_effect"),
                candidate_change=[effect_row(x) for x in delta.get("attributed",[])],
                indirect_change=[effect_row(x) for x in delta.get("indirect",[])],
                effect=clean(delta.get("outcome"),"delta"),raw_exposure_rounds=step_exposure.get(ref,[]),
                verified_shadow_rounds=frame_refs,model_citation_rounds=use,
                identical_native_reuse_rounds=[s["step_id"] for s in trace["steps"] if s.get("action_name")=="ReuseObservation" and (s.get("action_input") or {}).get("source_step")==ref])
            assert (frame_refs==base["raw_exposure_rounds"]) if e["status"]=="observed" else not frame_refs
        else:
            base["origin"]="native"
        profiles.append(base)
    assert len([x for x in profiles if x["origin"]=="automatic"])==verified["automatic_reads"]
    solution=dict(case=case,arm=arm,top3=predictions,prompt_hashes_verified=len(calls),
        structured_proposals=sum(len(f.get("proposals",[])) for f in shadow),
        rejected_semantic_frames=sum(bool(f.get("rejected")) for f in shadow),
        interventions=[dict(round=i.get("request_step"),mode=clean(i.get("mode"),"mode"),reason=clean(i.get("reason"),"reason"),
                            source_ref=i.get("source_ref") if type(i.get("source_ref")) is int else None)
                       for i in state.get("interventions",[])],
        steps=timeline,receipts=profiles)
    if case.endswith("/scheduling/66"):
        raw_target=result["predictions"][0]["fault_object"]
        if isinstance(raw_target,str) and raw_target.startswith("app/"):
            solution["scheduler"]=scheduler_analysis(case,raw_target,entries,state,shadow)
    return solution


def blind_stage(base,runs,plan,verified):
    rows=[audit_one(plan,runs,case,arm) for case,arm in freeze_identity(plan)]
    data=dict(plan_id=PLAN,archive_files_verified=verified,prompt_hashes_verified=sum(r["prompt_hashes_verified"] for r in rows),
              label_reads=0,provider_calls=0,rows=rows)
    write(base/"findings-label-free.json",data)
    print("AUDIT_PUBLIC "+json.dumps(dict(plan_id=PLAN,archive_files_verified=verified,prompt_hashes_verified=data["prompt_hashes_verified"],
                          official_labels_read=False,provider_calls=0,arms=len(rows))),flush=True)


def reference_overlay(base):
    # Run in a separate process only after label-free audit has been committed to disk.
    runs=base/"runs"
    plan=verify_plan(ROOT,read(runs/"plan.json"))
    original=read(base/"summary/verified-summary.json")
    report=score(ROOT,runs)
    assert original["plan_id"]==PLAN and report["common_scored_cases"]==3
    from evaluation import load_ground_truth, prediction_scores
    out=[]
    for case,arm in freeze_identity(plan):
        _,category,number=case.split("/")
        truth=load_ground_truth(ROOT/"process-label/boutique"/category,number)
        preds=read(arm_path(runs,case,arm)/"result.json")["predictions"]
        reference=ranks([dict(rank=0,fault_object=truth["fault_object"],root_cause=truth["root_cause"])])[0]
        metrics=next(s["metrics"] for s in report["per_case_metrics"] if s["case"]==case and s["arm"]==arm)
        original_found=next(s["arms"][arm]["official_metrics"] for s in original["outcomes"]["case_statuses"] if s["case"]==case)
        assert {k:metrics[k] for k in ("CA","FA","JRA")}==original_found
        true_rank=next((i for i,p in enumerate(preds,1) if prediction_scores([p],truth)["JRA"]==1),None)
        out.append(dict(case=case,arm=arm,reference=reference,official=original_found,exact_pair_rank=true_rank))
    write(base/"official-overlay.json",dict(plan_id=PLAN,unchanged_scorer=True,no_reuse_in_diagnosis=True,rows=out))
    print("AUDIT_PUBLIC "+json.dumps(dict(official_scores_verified=6,common_pairs=3,no_provider=True)),flush=True)


def main():
    parse=argparse.ArgumentParser()
    parse.add_argument("mode",choices=("restore","blind","overlay"))
    parse.add_argument("base",type=Path)
    args=parse.parse_args()
    privacy_guard(blind=args.mode!="overlay")
    if args.mode=="restore":
        _,_,count=file_verification(args.base)
        print("AUDIT_PUBLIC "+json.dumps(dict(sha256_inputs_verified=count,plan_id=PLAN,provider_calls=0)),flush=True)
    elif args.mode=="blind":
        runs=args.base/"runs"
        plan=verify_plan(ROOT,read(runs/"plan.json"))
        verified=len(read(runs/"archive-manifest.json")["sha256"])
        blind_stage(args.base,runs,plan,verified)
    else:
        reference_overlay(args.base)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        # Never print exception arguments (may contain sensitive raw text).
        import traceback
        lines=[(Path(f.filename).name,f.name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        print("AUDIT_ERROR "+json.dumps(dict(audit_error=type(exc).__name__,locations=lines)),file=sys.stderr)
        sys.exit(1)
