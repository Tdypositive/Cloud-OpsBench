"""Main native-Agent 2x2 development experiment.

No provider calls in prepare, report or score. Paid execution needs an exact
frozen plan and explicit live authorization. Each arm runs in a new process,
using the original native run_case (baseline) or its native harness with the
independently enabled treatments. Evaluation uses unchanged official traces.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace

from run_development import (ROOT,case_fingerprint,native_source_fingerprint,
    research_source_fingerprint,revision,load_cohort,validate_configuration,
    read,write,METRICS,mean,scored_outcomes)
from experiment_execution import (append_event,bind_endpoint,model_accounting,
    resume_boundary,session_error_path)

ARMS=("native_baseline","native_cdea","native_asrs","native_cdea_asrs")
FLAGS=dict(zip(ARMS,((False,False),(True,False),(False,True),(True,True))))
CONTRASTS=((ARMS[0],ARMS[1]),(ARMS[0],ARMS[2]),(ARMS[0],ARMS[3]),
           (ARMS[1],ARMS[3]),(ARMS[2],ARMS[3]))
PROTOCOL=ROOT/"research/rca_evidence/archive/native_pilots/MAIN_EXPERIMENT_PROTOCOL.md"


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),
                                    ensure_ascii=False).encode()).hexdigest()


def arm_path(root,case,arm):
    if arm not in FLAGS or not re.fullmatch(r"boutique/[a-z_]+/[0-9]+",case):
        raise ValueError("Unplanned arm or invalid native case")
    return Path(root)/case/arm


def make_plan(root,cases,*,cohort_digest,model,temperature,qwen,settings,seed,shared_output_protocol=True,provider_timeout_seconds=180,ranked_asrs=False,adaptive_asrs=False,joint_asrs=False,bounded_asrs=False,focused_cdea=False,selected_arms=None,selective_asrs=False,stateful_cdea=False,node_event_lines=False,quiet_placement=False,retain_after_symptom=False,gap_guidance=False,evidence_guidance=False,address_guidance=False,state_summary_pair=False,
              gap_lifecycle=False, supplemental_checks=False, selective_supplement=False):
    if any(type(flag) is not bool for flag in (gap_lifecycle, supplemental_checks, selective_supplement)):
        raise ValueError("Expected boolean lifecycle and supplemental options")
    if gap_lifecycle and (address_guidance is not True or shared_output_protocol is not True
                          or state_summary_pair or ranked_asrs):
        raise ValueError("Gap tracking requires standalone v3 and shared output without summary or ASRS")
    if supplemental_checks and not gap_lifecycle:
        raise ValueError("Supplemental checks require gap tracking")
    if selective_supplement and not supplemental_checks:
        raise ValueError("Selective admission requires supplemental checks")
    if type(retain_after_symptom) is not bool or (retain_after_symptom and not quiet_placement):
        raise ValueError("Symptom retention requires quiet placement")
    selected_arms=ARMS if selected_arms is None else selected_arms
    if (not isinstance(selected_arms,(list,tuple)) or not selected_arms
            or any(not isinstance(a,str) or a not in FLAGS for a in selected_arms)
            or len(set(selected_arms))!=len(selected_arms)):
        raise ValueError("Select distinct known development arms")
    selected_arms=tuple(a for a in ARMS if a in selected_arms)
    if type(state_summary_pair) is not bool or (state_summary_pair and (
            selected_arms != ARMS[:2] or address_guidance is not True or not shared_output_protocol
            or ranked_asrs or adaptive_asrs or joint_asrs or bounded_asrs or selective_asrs)):
        raise ValueError("Summary comparison requires paired v3 slots with the shared format and no ASRS")
    if type(address_guidance) is not bool or (address_guidance and evidence_guidance is not True):
        raise ValueError("Address comparison requires standalone evidence guidance")
    if type(evidence_guidance) is not bool or (evidence_guidance and gap_guidance is not False):
        raise ValueError("Select only one CDEA guidance version")
    if type(gap_guidance) is not bool or ((gap_guidance or evidence_guidance) and (
            quiet_placement or focused_cdea or stateful_cdea or node_event_lines
            or "native_cdea" not in selected_arms or any(FLAGS[a][1] for a in selected_arms))):
        raise ValueError("Gap guidance requires standalone CDEA")
    if type(quiet_placement) is not bool or (quiet_placement and (
            focused_cdea or stateful_cdea or node_event_lines or "native_cdea" not in selected_arms
            or any(FLAGS[a][1] for a in selected_arms))):
        raise ValueError("Quiet placement requires standalone CDEA without other interventions")
    if type(node_event_lines) is not bool or (node_event_lines and (
            not stateful_cdea or "native_cdea" not in selected_arms or any(FLAGS[a][1] for a in selected_arms))):
        raise ValueError("Node event lines require stateful CDEA without ASRS")
    if type(selective_asrs) is not bool or (selective_asrs and not any(FLAGS[a][1] for a in selected_arms)):
        raise ValueError("Selective review requires an ASRS arm")
    if selective_asrs:
        ranked_asrs=adaptive_asrs=joint_asrs=bounded_asrs=True
    if type(stateful_cdea) is not bool or (stateful_cdea and (
            focused_cdea or not any(FLAGS[a][0] for a in selected_arms))):
        raise ValueError("Choose stateful guidance only for a plan with CDEA, without focused guidance")
    if type(focused_cdea) is not bool:
        raise ValueError("Expected boolean focused CDEA opt-in")
    if type(bounded_asrs) is not bool or (bounded_asrs and not joint_asrs):
        raise ValueError("Bounded ASRS requires joint ASRS opt-in")
    if type(joint_asrs) is not bool or (joint_asrs and not adaptive_asrs):
        raise ValueError("Joint ASRS requires adaptive ASRS opt-in")
    if type(adaptive_asrs) is not bool or (adaptive_asrs and not ranked_asrs):
        raise ValueError("Adaptive ASRS requires explicit ranked ASRS opt-in")
    if type(ranked_asrs) is not bool:
        raise ValueError("Expected boolean ranked ASRS option")
    if type(shared_output_protocol) is not bool:
        raise ValueError("Expected boolean shared output protocol")
    validate_configuration(model,temperature,qwen,settings)
    if type(provider_timeout_seconds) is not int or provider_timeout_seconds<=0:
        raise ValueError("Invalid provider timeout")
    if settings["tools"]!=settings["models"]:
        raise ValueError("Native main comparison requires equal tool/model ceilings")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*",model) or ".." in model:
        raise ValueError("Model identifier cannot form a native trace path")
    if not cases or len(set(cases))!=len(cases) or type(seed) is not int:
        raise ValueError("Distinct explicit development cases and seed required")
    rng=random.Random(seed)
    order=sorted(cases)
    rng.shuffle(order)
    assignments=[]
    for case in order:
        arms=list(selected_arms)
        rng.shuffle(arms)
        assignments.append({"case":case,"arms":arms,"files":case_fingerprint(root,case)})
    plan={"schema":1,"purpose":"native_main_development_only_not_confirmatory",
          "code_revision":revision(ROOT),"native_source_fingerprint":native_source_fingerprint(root),
          "research_source_fingerprint":research_source_fingerprint(),
          "protocol_sha256":hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),
          "cohort_sha256":cohort_digest,"seed":seed,"model":model,
          "temperature":temperature,"qwen":qwen,"settings":settings,
          "arms":list(selected_arms),"arm_flags":{k:dict(cdea=FLAGS[k][0],asrs=FLAGS[k][1]) for k in selected_arms},
          "assignments":assignments,"automatic_retries":0,"provider_timeout_seconds":provider_timeout_seconds}
    if gap_lifecycle:
        plan.update(gap_lifecycle=True, supplemental_checks=supplemental_checks,
                    selective_supplement=selective_supplement)
        plan["arm_flags"]["native_cdea"].update(tracking_versions(plan, True))
    if state_summary_pair:
        # The branch ledger has two native execution slots. Both run the v3 harness here.
        plan["state_summary_pair"]=True
        plan["arm_flags"]={k:dict(cdea=True,asrs=False,state_summary=k=="native_cdea")
                           for k in selected_arms}
    if shared_output_protocol:
        plan["shared_output_protocol"]=True
    if ranked_asrs:
        plan["ranked_asrs"]=True
    if adaptive_asrs:
        plan["adaptive_asrs"]=True
    if joint_asrs:
        plan["joint_asrs"]=True
    if selective_asrs:
        plan["selective_asrs"]=True
    if bounded_asrs:
        plan["bounded_asrs"]=True
    if stateful_cdea:
        plan["stateful_cdea"]=True
    if address_guidance:
        plan["address_guidance"]=True
    if evidence_guidance:
        plan["evidence_guidance"]=True
    if gap_guidance:
        plan["gap_guidance"]=True
    if quiet_placement:
        plan["quiet_placement"]=True
    if retain_after_symptom:
        plan["retain_after_symptom"]=True
    if node_event_lines:
        plan["node_event_lines"]=True
    if focused_cdea:
        plan["focused_cdea"]=True
    return dict(plan,plan_id=digest(plan))


def verify_plan(root,plan):
    if plan.get("purpose")!="native_main_development_only_not_confirmatory":
        raise ValueError("Expected frozen native main plan")
    cases=[row["case"] for row in plan["assignments"]]
    regenerated=make_plan(root,cases,cohort_digest=plan["cohort_sha256"],model=plan["model"],
        temperature=plan["temperature"],qwen=plan["qwen"],settings=plan["settings"],seed=plan["seed"],
        shared_output_protocol=plan.get("shared_output_protocol",False),
        provider_timeout_seconds=plan["provider_timeout_seconds"],
        ranked_asrs=plan.get("ranked_asrs",False),adaptive_asrs=plan.get("adaptive_asrs",False),joint_asrs=plan.get("joint_asrs",False),bounded_asrs=plan.get("bounded_asrs",False),focused_cdea=plan.get("focused_cdea",False),selected_arms=plan["arms"],selective_asrs=plan.get("selective_asrs",False),stateful_cdea=plan.get("stateful_cdea",False),node_event_lines=plan.get("node_event_lines",False),quiet_placement=plan.get("quiet_placement",False),
        gap_lifecycle=plan.get("gap_lifecycle",False),
        supplemental_checks=plan.get("supplemental_checks",False),
        selective_supplement=plan.get("selective_supplement",False),
        state_summary_pair=plan.get("state_summary_pair",False),
        address_guidance=plan.get("address_guidance",False),
        evidence_guidance=plan.get("evidence_guidance",False),
        gap_guidance=plan.get("gap_guidance",False),retain_after_symptom=plan.get("retain_after_symptom",False))
    if regenerated!=plan or digest(regenerated)!=digest(plan):
        raise ValueError("Native main plan, source, data or order differs from frozen design")
    return plan


def envelope(plan):
    n=len(plan["assignments"])*len(plan["arms"])
    return {"planned_cases":len(plan["assignments"]),"planned_runs":n,
            "maximum_model_requests":n*plan["settings"]["models"],
            "maximum_charged_tools":n*plan["settings"]["tools"],
            "live_model_requests":0}


def frozen_asrs_policy(plan,asrs):
    if not asrs or not plan.get("ranked_asrs",False):
        return None
    return ("selective_observable_v1" if plan.get("selective_asrs",False) else
            "bounded_observable_v1" if plan.get("bounded_asrs",False) else
            "joint_observable_v1" if plan.get("joint_asrs",False) else
            "adaptive_observable_v1" if plan.get("adaptive_asrs",False) else "ranked_observable_v1")


def frozen_cdea_policy(plan,cdea):
    if cdea and plan.get("evidence_guidance"):
        from cdea_integrated import POLICY, ADDRESS_POLICY
        return ADDRESS_POLICY if plan.get("address_guidance") else POLICY
    if cdea and plan.get("gap_guidance"):
        from cdea_gap_guidance import POLICY
        return POLICY
    if cdea and plan.get("quiet_placement"):
        from cdea_quiet_placement import POLICY, RETENTION_POLICY
        return RETENTION_POLICY if plan.get("retain_after_symptom") else POLICY
    if cdea and plan.get("stateful_cdea"):
        from cdea_online_state import POLICY
        return POLICY
    from cdea_focused_progress import POLICY
    return POLICY if cdea and plan.get("focused_cdea",False) else None


def tracking_versions(plan, cdea):
    if not (cdea and plan.get("gap_lifecycle")):
        return {}
    versions = {"gap_lifecycle_version": "cdea_lifecycle_v1"}
    if plan["supplemental_checks"]:
        from cdea_supplement import POLICY, SELECTIVE_POLICY
        versions["supplement_version"] = SELECTIVE_POLICY if plan["selective_supplement"] else POLICY
    return versions


def arm_flags(plan,arm):
    return (True,False) if plan.get("state_summary_pair") else FLAGS[arm]


def write_execution(path,arm,plan,elapsed,*,fixture=False):
    cdea,asrs=arm_flags(plan,arm)
    write(path/"execution.json",{"plan_id":plan["plan_id"],"arm":arm,"cdea":cdea,"asrs":asrs,
        "semantic_mode":"assisted" if asrs else "off","elapsed_seconds":elapsed,
        "fixture":fixture,**tracking_versions(plan,cdea),**({"asrs_policy_version":frozen_asrs_policy(plan,asrs)}
            if frozen_asrs_policy(plan,asrs) is not None else {}),
        **({"cdea_policy_version":frozen_cdea_policy(plan,cdea)}
            if frozen_cdea_policy(plan,cdea) is not None else {})})


def worker(root,plan,case,arm,path,api_base):
    from adapters import model_configuration
    from openai import OpenAI
    verify_plan(root,plan)
    if not any(a["case"]==case and arm in a["arms"] for a in plan["assignments"]):
        raise ValueError("Worker assignment absent from frozen plan")
    endpoint,secret=model_configuration(SimpleNamespace(model=plan["model"],api_base=api_base))
    cdea,asrs=arm_flags(plan,arm)
    settings=plan["settings"]
    start=time.perf_counter()
    if not (cdea or asrs):
        from native_baseline import execute
        execute(root,case,path,model=plan["model"],temperature=plan["temperature"],
                steps=settings["models"],diagnostic_tokens=settings["diagnostic_tokens"],
                qwen=plan["qwen"],endpoint=endpoint,secret=secret,
                shared_output_protocol=plan.get("shared_output_protocol",False),
                provider_timeout_seconds=plan["provider_timeout_seconds"])
    else:
        from native_treatment import execute
        with OpenAI(base_url=endpoint,api_key=secret,max_retries=0,timeout=plan["provider_timeout_seconds"]) as sdk:
            from overnight_budget import guard
            def create(**payload):
                return guard(sdk.chat.completions.create, endpoint=endpoint,
                             timeout=plan["provider_timeout_seconds"], payload=payload)
            guarded=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
            execute(root,case,path,cdea=cdea,asrs=asrs,settings=settings,model=plan["model"],
                    temperature=plan["temperature"],qwen=plan["qwen"],sdk=guarded,
                    shared_output_protocol=plan.get("shared_output_protocol",False),
                    best_effort=asrs and plan.get("ranked_asrs",False),
                    adaptive_review=asrs and plan.get("adaptive_asrs",False),
                    joint_review=asrs and plan.get("joint_asrs",False),
                    bounded_code_review=asrs and plan.get("bounded_asrs",False),
                    selective_review=asrs and plan.get("selective_asrs",False),
                    focused_cdea=cdea and plan.get("focused_cdea",False),
                    stateful_cdea=cdea and plan.get("stateful_cdea",False),
                    gap_lifecycle=cdea and plan.get("gap_lifecycle",False),
                    supplemental_checks=cdea and plan.get("supplemental_checks",False),
                    selective_supplement=cdea and plan.get("selective_supplement",False),
                    state_summary=plan.get("state_summary_pair",False) and arm=="native_cdea",
                    address_guidance=cdea and plan.get("address_guidance",False),
                    evidence_guidance=cdea and plan.get("evidence_guidance",False),
                    gap_guidance=cdea and plan.get("gap_guidance",False),
                    quiet_placement=cdea and plan.get("quiet_placement",False),
                    retain_after_symptom=cdea and plan.get("retain_after_symptom",False),
                    node_event_lines=cdea and plan.get("node_event_lines",False))
    write_execution(path,arm,plan,time.perf_counter()-start)


def run(root,plan,output,api_base):
    """One fresh process per assignment. Never retry an attempted arm."""
    from adapters import model_configuration
    verify_plan(root,plan)
    endpoint,secret=model_configuration(SimpleNamespace(model=plan["model"],api_base=api_base))
    old=os.umask(0o077)
    try:
        resume_boundary(output,plan,resume=False)
        bind_endpoint(output,endpoint,resume=False)
        errors=[]
        for item in plan["assignments"]:
            for arm in item["arms"]:
                case=item["case"]
                path=arm_path(output,case,arm)
                append_event(output,{"event":"started","case":case,"arm":arm})
                # Credentials are never passed as command arguments or written
                # to the plan. Raw child output stays private, not in CI logs.
                env=os.environ.copy()
                env.update(RCA_API_BASE=endpoint,RCA_API_KEY=secret)
                env.pop("RCA_TRACE_ARCHIVE_PASSPHRASE",None)
                env["RCA_CAPTURE_MODEL_PROMPTS"]="1"
                cmd=[sys.executable,str(Path(__file__).resolve()),"worker",
                     "--plan",str(output/"plan.json"),"--case",case,"--arm",arm,
                     "--output",str(path),"--authorize-live"]
                completed=subprocess.run(cmd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                if completed.returncode:
                    errors.append({"case":case,"arm":arm,"reason":"worker_failed"})
                    append_event(output,{"event":"worker_failed","case":case,"arm":arm})
                    write(session_error_path(output),errors)
                    return
                try:
                    record=arm_record(path,case,arm,plan,allow_fixture=False)
                    if record is None:
                        raise ValueError("Worker returned without result")
                except (ValueError,OSError,KeyError,TypeError) as exc:
                    errors.append({"case":case,"arm":arm,"reason":"arm_validation_failed",
                                   "error_type":type(exc).__name__})
                    append_event(output,{"event":"arm_validation_failed","case":case,"arm":arm})
                    write(session_error_path(output),errors)
                    return
                append_event(output,{"event":"completed","case":case,"arm":arm,
                                     "status":record["status"],"model_calls":record["model_calls"],
                                     "tools":record["tools"]})
                print(json.dumps({"case":case,"arm":arm,"status":record["status"],
                                  "model_calls":record["model_calls"],"tools":record["tools"]}),flush=True)
                accounting=record["model_accounting"]
                if (accounting["provider_stop"] is not None or record["status"]=="run_failure"
                        or any(k!="received" for k in accounting["status_counts"])):
                    append_event(output,{"event":"provider_halt","case":case,"arm":arm})
                    write(session_error_path(output),errors)
                    return
        write(session_error_path(output),errors)
    finally:
        os.umask(old)


def arm_record(path,case,arm,plan,*,allow_fixture=False):
    if not any(item["case"]==case and arm in item["arms"] for item in plan["assignments"]):
        raise ValueError("Result outside frozen development assignment")
    result_path=path/"result.json"
    if not result_path.is_file():
        return None
    result=read(result_path)
    execution=read(path/"execution.json")
    cdea,asrs=arm_flags(plan,arm)
    if (execution.get("plan_id")!=plan["plan_id"] or execution.get("arm")!=arm
            or (execution.get("cdea"),execution.get("asrs"))!=(cdea,asrs)
            or (execution.get("fixture") is not False and not allow_fixture)
            or result.get("case")!=case or (result.get("cdea"),result.get("asrs"))!=(cdea,asrs)
            or (result.get("fixture") is True and not allow_fixture)):
        raise ValueError("Native arm provenance mismatch")
    policy=frozen_asrs_policy(plan,asrs)
    if execution.get("asrs_policy_version")!=policy or result.get("asrs_policy_version")!=policy:
        raise ValueError("Native ASRS stopping policy differs from frozen assignment")
    cdea_policy=frozen_cdea_policy(plan,cdea)
    if execution.get("cdea_policy_version")!=cdea_policy or result.get("cdea_policy_version")!=cdea_policy:
        raise ValueError("Native CDEA policy differs from frozen assignment")
    versions = tracking_versions(plan, cdea)
    for key, filename in (("gap_lifecycle_version", "gap_history.json"), ("supplement_version", "supplement.json")):
        if (any(record.get(key) != versions.get(key) for record in (execution, result))
                or (path / filename).exists() != (key in versions)):
            raise ValueError("Tracking artifacts differ from frozen assignment")
    if "supplement_version" not in versions and any(
            k in result for k in ("supplemental_reads", "budget_blocked_supplements")):
        raise ValueError("Unexpected supplemental accounting")
    settings=plan["settings"]
    summary=bool(plan.get("state_summary_pair") and arm=="native_cdea")
    if result.get("state_summary_version")!=("local_evidence_delta_v1" if summary else None):
        raise ValueError("Unexpected state summary assignment")
    expected=settings if (cdea or asrs) else {k:settings[k] for k in ("tools","models","diagnostic_tokens")}
    if result.get("settings")!=expected:
        raise ValueError("Native arm settings differ")
    trace=read(path/"trace.json")
    name=case.split("/")[-1]
    if plan.get("state_summary_pair"):
        from cdea_state_summary import MARK
        if any(s["prompt"].count(MARK)>int(summary) for s in trace["steps"]):
            raise ValueError("Unexpected state summary in paired prompt")
    if not (cdea or asrs):
        system,category,_=case.split("/")
        raw=path/"native"/system/plan["model"]/category/name/(name+".json")
        entry="agents/cloudops_skill_agent/run.py:run_case"
    else:
        raw=path/"native"/(name+".json")
        entry="agents/cloudops_skill_agent/harness/harness.py:CloudOpsHarness.run_case"
    if (result.get("native_entry")!=entry or trace.get("case_id")!=name
            or trace.get("metadata",{}).get("model_name")!=plan["model"]
            or trace.get("max_steps")!=settings["models"]
            or raw.read_bytes()!=(path/"trace.json").read_bytes()):
        raise ValueError("Original native trace identity mismatch")
    accepted=result["status"]=="accept"
    if accepted!=(trace.get("stop_reason")=="submit") or accepted!=bool(result["predictions"]):
        raise ValueError("Native submission status mismatch")
    if accepted and json.loads(trace["final_answer"])["top_3_predictions"]!=result["predictions"]:
        raise ValueError("Native prediction changed")
    account=model_accounting(path/"model.jsonl")
    if (account["requests"]!=result["model_calls"] or not 0<=result["model_calls"]<=settings["models"]
            or not 0<=result["tools"]<=settings["tools"]):
        raise ValueError("Native shared budget or journal mismatch")
    native_reads=sum(s.get("action_type")=="tool" for s in trace["steps"])
    events=read(path/"reviews.json") if (cdea or asrs) else []
    ledger=read(path/"ledger.json") if (cdea or asrs) else []
    advice=read(path/"advice.json") if (cdea or asrs) else []
    automatic=[e for e in ledger if e["step"]<0]
    if not cdea and (automatic or advice):
        raise ValueError("Acquisition disabled but CDEA artifacts present")
    journal=[json.loads(line) for line in (path/"model.jsonl").read_text().splitlines() if line.strip()]
    # A paid journal must contain full prompt receipts; fixture journals
    # may omit them only when the test did not opt into private capture.
    if any((not allow_fixture or "prompt" in r)
           and (not isinstance(r.get("prompt"),str)
                or hashlib.sha256(r["prompt"].encode()).hexdigest()!=r.get("prompt_sha256"))
           for r in journal):
        raise ValueError("Missing or altered private model prompt")
    from shared_output_protocol import verify_delivery
    verify_delivery(trace,journal,events,plan.get("shared_output_protocol",False),allow_missing=allow_fixture)
    from cdea_focused_progress import verify_delivery as verify_focused_delivery
    verify_focused_delivery(trace,journal,events,cdea and plan.get("focused_cdea",False),allow_missing=allow_fixture)
    from cdea_online_state import verify_delivery as verify_online
    verify_online(trace,ledger,result,cdea and plan.get("stateful_cdea",False))
    if any(r.get("status")=="received" and r.get("model")!=plan["model"] for r in journal):
        raise ValueError("Provider returned an unexpected model identifier")
    if not asrs and (events or any(r.get("request_kind")=="performance_semantic_shadow" for r in journal)):
        raise ValueError("Stopping disabled but ASRS artifacts present")
    blocked=sum(s.get("action_type")=="tool" and s.get("error")=="Shared tool budget exhausted"
                for s in trace["steps"]) if (cdea or asrs) else 0
    from native_receipt_reuse import verify_reuse
    verify_reuse(trace,ledger,result.get("reused_native_attempts",0),cdea=cdea)
    if result.get("budget_blocked_native_attempts",0)!=blocked or result["tools"]!=native_reads+len(automatic)-blocked:
        raise ValueError("Native and automatic read accounting mismatch")
    if (cdea or asrs):
        observations=read(path/"observations.json")
        if len(observations)!=len(ledger):
            raise ValueError("Missing observation receipt")
        for e,o in zip(ledger,observations,strict=True):
            if (o["step"]!=e["step"] or o["tool"]!=e["tool"] or o["arguments"]!=e["args"]
                    or o["observation_sha256"]!=e["observation_sha256"]
                    or hashlib.sha256(o["observation"].encode()).hexdigest()!=e["observation_sha256"]):
                raise ValueError("Raw observation receipt mismatch")
        if versions:
            from native_treatment import verify_tracking
            verify_tracking(ROOT, case, path, trace, ledger, observations, advice, result,
                            supplemental=plan["supplemental_checks"], selective=plan["selective_supplement"])
        elif cdea and plan.get("evidence_guidance"):
            from cdea_integrated import verify
            verify(trace,ledger,advice,address=plan.get("address_guidance",False))
        if cdea and plan.get("gap_guidance"):
            from cdea_gap_guidance import verify as verify_gaps
            verify_gaps(trace,ledger,advice)
        if cdea and plan.get("quiet_placement"):
            from cdea_quiet_placement import verify as verify_quiet
            verify_quiet(trace,advice,retain_after_symptom=plan.get("retain_after_symptom",False))
        enabled=cdea and plan.get("node_event_lines",False)
        if result.get("node_event_lines",False)!=enabled:
            raise ValueError("Node evidence option differs from frozen plan")
        if enabled:
            from cdea_event_delivery import verify
            verify(trace,ledger,observations,advice,enabled)
    if asrs:
        if any(e.get("asrs_error") for e in events) and accepted:
            raise ValueError("Accepted result has a validator error")
        if not cdea and any(e.get("strict_followups") for e in events):
            raise ValueError("ASRS-only automatic follow-up")
        if accepted:
            if not events or events[-1].get("decision")!="accept":
                raise ValueError("ASRS acceptance missing matched stopping event")
        if accepted or policy is not None:
            from semantic_experiment_guard import verify_semantic_result
            verify_semantic_result(path,"assisted",result,events)
    row={"case":case,"arm":arm,"status":result["status"],"tools":result["tools"],
            "model_calls":result["model_calls"],"model_accounting":account,
            "automatic_reads":len(automatic),"elapsed_seconds":execution["elapsed_seconds"]}
    row.update(versions)
    if "supplement_version" in versions:
        row.update(supplemental_reads=result["supplemental_reads"],
                   budget_blocked_supplements=result["budget_blocked_supplements"])
    if cdea_policy is not None:
        row["cdea_policy_version"]=cdea_policy
    if policy is not None:
        row["asrs_policy_version"]=policy
        row["stopping_qualification"]=events[-1].get("verification") if accepted else None
        row["ranked_submission"]=bool(accepted and events[-1].get("ranked_submission"))
    return row


def ranked_outcomes(rows, metrics, arms=ARMS):
    """Supplementary stratification of official scores; no label access here."""
    groups={}
    for arm in arms:
        if not FLAGS[arm][1]:
            continue
        counts=Counter()
        for row in rows:
            if row["arm"]!=arm or row["status"]!="accept":
                continue
            group="ranked" if row.get("ranked_submission") else "other_acceptance"
            m=metrics.get((row["case"],arm))
            outcome="unscored" if m is None else "correct" if m["JRA"]==1 else "incorrect"
            counts[group+"_"+outcome]+=1
        groups[arm]=dict(counts)
    return groups


def report(root,output,*,allow_fixture=False):
    plan=verify_plan(root,read(output/"plan.json"))
    rows=[]
    for item in plan["assignments"]:
        for arm in item["arms"]:
            case=item["case"]
            row=arm_record(arm_path(output,case,arm),case,arm,plan,allow_fixture=allow_fixture)
            if row is not None:
                rows.append(row)
    return {"scope":"native_main_development_label_free","plan_id":plan["plan_id"],
            "planned_runs":sum(len(item["arms"]) for item in plan["assignments"]),"completed":len(rows),
            "arms":{arm:{"statuses":dict(Counter(r["status"] for r in rows if r["arm"]==arm)),
                         "mean_charged_tools":mean([r["tools"] for r in rows if r["arm"]==arm]),
                         "mean_model_requests":mean([r["model_calls"] for r in rows if r["arm"]==arm]),
                         "mean_tokens_complete_usage_only":mean([r["model_accounting"]["total_tokens"] for r in rows
                              if r["arm"]==arm and r["model_accounting"]["total_tokens"] is not None]),
                         "automatic_reads":sum(r["automatic_reads"] for r in rows if r["arm"]==arm)}
                    for arm in plan["arms"]},"runs":rows}


def score(root,output,*,allow_fixture=False):
    # All result contracts are checked before the official scorer sees labels.
    diagnostics=report(root,output,allow_fixture=allow_fixture)
    plan=read(output/"plan.json")
    cases=[i["case"] for i in plan["assignments"]]
    arms=tuple(plan["arms"])
    contrasts=[(a,b) for a,b in CONTRASTS if a in arms and b in arms]
    statuses={(r["case"],r["arm"]):r["status"] for r in diagnostics["runs"]}
    sys.path.insert(0,str(root/"agents/cloudops_skill_agent"))
    from evaluation import evaluate_case,load_ground_truth,prediction_scores
    from asrs_draft_score import terminal_draft
    metrics={}
    # The native evaluator does not count research automatic reads in its
    # process metrics. Preserve its output exactly and report charged tools
    # independently, never claim native steps equals total acquisition cost.
    rejected={arm:Counter() for arm in arms if FLAGS[arm][1]}
    losses={arm:Counter() for arm in rejected}
    from asrs_draft_score import review_loss_bucket,review_loss_summary
    with TemporaryDirectory(prefix="main-official-") as tmp:
        for (case,arm),status in statuses.items():
            _,category,name=case.split("/")
            labels=root/"process-label/boutique"/category
            if not (labels/name/"milestone.json").is_file():
                continue
            path=arm_path(output,case,arm)
            agent_root=Path(tmp)/arm/category
            dest=agent_root/name/(name+".json")
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path/"trace.json",dest)
            metrics[(case,arm)]=evaluate_case(name,labels,agent_root)["metrics"]
            if FLAGS[arm][1]:
                result,events=read(path/"result.json"),read(path/"reviews.json")
                draft,reason=terminal_draft(result,events)
                if plan.get("selective_asrs"):
                    bucket=review_loss_bucket(result,events,
                        lambda lead: prediction_scores([lead],load_ground_truth(labels,name))["JRA"]==1)
                    losses[arm][bucket]+=1
                if draft is not None:
                    correct=prediction_scores([draft],load_ground_truth(labels,name))["JRA"]==1
                    rejected[arm][status+("_correct" if correct else "_incorrect")]+=1
                else:
                    rejected[arm][reason]+=1
    common=[c for c in cases if all((c,a) in metrics for a in arms)]
    pairs={}
    for left,right in contrasts:
        matched=[c for c in cases if (c,left) in metrics and (c,right) in metrics]
        pairs[left+"->"+right]={"paired_cases":len(matched),"right_minus_left":{
            m:mean([metrics[(c,right)][m]-metrics[(c,left)][m] for c in matched]) for m in METRICS}}
    outcomes=scored_outcomes(cases,arms,metrics,statuses)
    def outcome(case,arm):
        status=statuses.get((case,arm)); m=metrics.get((case,arm))
        if status is None: return "missing_run"
        if status!="accept": return "not_accepted" if m is not None else "not_accepted_unscored"
        if m is None: return "accepted_unscored"
        return "correct_accept" if m["JRA"]==1 else "wrong_accept"
    outcomes["outcome_transitions_all_planned"]={a+"->"+b:dict(Counter(
        outcome(c,a)+"->"+outcome(c,b) for c in cases)) for a,b in contrasts}
    return {"scope":("offline_fixture_evaluator_test_not_experiment" if allow_fixture else
                     "official_evaluator_unchanged_native_main_traces_development_only"),
            "common_scored_cases":len(common),"planned_cases":len(cases),
            "metrics_on_common_cases":{a:{m:mean([metrics[(c,a)][m] for c in common]) for m in METRICS} for a in arms},
            "paired_contrasts":pairs,"paired_interaction":({m:mean([metrics[(c,ARMS[3])][m]-
                   metrics[(c,ARMS[1])][m]-metrics[(c,ARMS[2])][m]+metrics[(c,ARMS[0])][m] for c in common]) for m in METRICS}
                   if arms==ARMS else None),
            "planned_outcomes":outcomes,
            **({"review_loss_audit":{arm:review_loss_summary(v) for arm,v in losses.items()}}
                if plan.get("selective_asrs") else {}),
            "terminal_draft_counts":{a:dict(v) for a,v in rejected.items()},
            "correct_terminal_draft_rejection_rate":{a:v["abstain_correct"]/(v["accept_correct"]+v["abstain_correct"])
                if v["accept_correct"]+v["abstain_correct"] else None for a,v in rejected.items()},
            "per_case_metrics":[{"case":c,"arm":a,"metrics":m} for (c,a),m in sorted(metrics.items())],
            "official_process_metric_scope":"native_trace_only_automatic_reads_reported_separately",
            "diagnostics":diagnostics,
            **({"ranked_submission_outcomes":ranked_outcomes(diagnostics["runs"],metrics,arms)}
               if plan.get("ranked_asrs",False) else {})}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    commands=p.add_subparsers(dest="command",required=True)
    prepare=commands.add_parser("prepare")
    prepare.add_argument("--cohort",type=Path,required=True)
    prepare.add_argument("--plan",type=Path,required=True)
    prepare.add_argument("--model",default="qwen3.8-flash")
    prepare.add_argument("--temperature",type=float,default=0.0)
    prepare.add_argument("--qwen",action=argparse.BooleanOptionalAction,default=False,
                         help="Legacy opt-in: explicitly disable Qwen thinking; default omits enable_thinking")
    prepare.add_argument("--ceiling",type=int,default=200)
    prepare.add_argument("--diagnostic-tokens",type=int,default=4096)
    prepare.add_argument("--review-tokens",type=int,default=16384)
    prepare.add_argument("--provider-timeout-seconds",type=int,default=180)
    prepare.add_argument("--seed",type=int,default=20261208)
    prepare.add_argument("--shared-output-protocol",action=argparse.BooleanOptionalAction,default=True)
    prepare.add_argument("--ranked-asrs",action="store_true",
                         help="Freeze opt-in ranked ASRS for the two ASRS-enabled arms only")
    prepare.add_argument("--adaptive-asrs",action="store_true",
                         help="Opt into adaptive review; requires --ranked-asrs")
    prepare.add_argument("--joint-asrs",action="store_true",help="Joint review requires --adaptive-asrs")
    prepare.add_argument("--bounded-asrs",action="store_true",help="Bounded code review requires --joint-asrs")
    prepare.add_argument("--selective-asrs",action="store_true",help="Use selective review including ranked, adaptive, joint and bounded policies")
    prepare.add_argument("--retain-after-symptom",action="store_true",
                          help="Repeat the same quiet placement packet once following a successful symptom choice")
    prepare.add_argument("--gap-lifecycle",action="store_true",help="Track v3 gaps after each read")
    prepare.add_argument("--supplemental-checks",action="store_true",help="Enable eligible supplemental reads with gap tracking")
    prepare.add_argument("--selective-supplement",action="store_true",help="Also require selective joint or link impact")
    prepare.add_argument("--address-guidance",action="store_true",help="Extend --evidence-guidance with scoped service address comparisons")
    prepare.add_argument("--evidence-guidance",action="store_true",help="CDEA v2: compare observed restrictions or suggest one missing check")
    prepare.add_argument("--gap-guidance",action="store_true",help="Suggest one scoped evidence check without executing it")
    prepare.add_argument("--quiet-placement",action="store_true",help="Only present corroborated joint placement evidence")
    prepare.add_argument("--node-event-lines",action="store_true",help="Enable scoped node history and line excerpts on standalone stateful CDEA")
    prepare.add_argument("--stateful-cdea",action="store_true",help="Freeze online evidence change tracking and adaptive investigation guidance")
    prepare.add_argument("--focused-cdea",action="store_true",help="Freeze focused comparison progress for CDEA arms only")
    prepare.add_argument("--arms",nargs="+",choices=ARMS,default=list(ARMS),help="Run only explicitly selected development arms; default preserves four-arm design")
    check=commands.add_parser("preflight")
    check.add_argument("--plan",type=Path,required=True)
    for name in ("run","worker"):
        x=commands.add_parser(name)
        x.add_argument("--plan",type=Path,required=True)
        x.add_argument("--output",type=Path,required=True)
        x.add_argument("--api-base")
        x.add_argument("--authorize-live",action="store_true")
        if name=="worker":
            x.add_argument("--case",required=True)
            x.add_argument("--arm",choices=ARMS,required=True)
    for name in ("report","score"):
        x=commands.add_parser(name)
        x.add_argument("--output",type=Path,required=True)
        x.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    if args.command=="prepare":
        cases,cohort=load_cohort(args.cohort)
        plan=make_plan(ROOT,cases,cohort_digest=cohort,model=args.model,temperature=args.temperature,
            qwen=args.qwen,
            settings={"tools":args.ceiling,"models":args.ceiling,
                "diagnostic_tokens":args.diagnostic_tokens,"review_tokens":args.review_tokens},seed=args.seed,
            shared_output_protocol=args.shared_output_protocol,provider_timeout_seconds=args.provider_timeout_seconds,
            ranked_asrs=args.ranked_asrs,adaptive_asrs=args.adaptive_asrs,joint_asrs=args.joint_asrs,bounded_asrs=args.bounded_asrs,focused_cdea=args.focused_cdea,selected_arms=args.arms,selective_asrs=args.selective_asrs,stateful_cdea=args.stateful_cdea,node_event_lines=args.node_event_lines,quiet_placement=args.quiet_placement,
            gap_lifecycle=args.gap_lifecycle, supplemental_checks=args.supplemental_checks,
            selective_supplement=args.selective_supplement,
            address_guidance=args.address_guidance,evidence_guidance=args.evidence_guidance,gap_guidance=args.gap_guidance,retain_after_symptom=args.retain_after_symptom)
        write(args.plan,plan)
        print(json.dumps({"plan_id":plan["plan_id"],**envelope(plan)}))
    elif args.command=="preflight":
        plan=verify_plan(ROOT,read(args.plan))
        print(json.dumps({"plan_id":plan["plan_id"],"source_data_order_verified":True,**envelope(plan)}))
    elif args.command in {"run","worker"}:
        if not args.authorize_live:
            p.error("Explicit paid experiment authorization required")
        plan=read(args.plan)
        if args.command=="run":
            run(ROOT,plan,args.output.resolve(),args.api_base)
        else:
            worker(ROOT,plan,args.case,args.arm,args.output.resolve(),args.api_base)
    else:
        result=report(ROOT,args.output) if args.command=="report" else score(ROOT,args.output)
        write(args.out,result)
        print(json.dumps({"scope":result["scope"],"output_written":True}))


if __name__=="__main__":
    main()
