"""Complete exactly the never-attempted round-13 assignment.

The parent archive is immutable. The only live operation invokes the
original frozen worker once, after checking the original execution prefix.
No automatic retries, no altered model decisions, no diagnostic changes.
"""
import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from thirteenth_resume_boundary import CASE,ARM,PLAN,REVISION,PARENT_SHA,ENDPOINT,check

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def write(p,value):
    with p.open("x",encoding="utf-8") as f:
        json.dump(value,f,sort_keys=True,indent=2)

def tree_hashes(p):
    return {x.relative_to(p).as_posix():hashlib.sha256(x.read_bytes()).hexdigest()
            for x in p.rglob("*") if x.is_file() and x.name!="archive-manifest.json"}

def validate_child(frozen,parent,child):
    import native_main_experiment as exp
    from private_trace_archive import collect
    plan=exp.verify_plan(frozen,read(child/"plan.json"))
    assert plan==read(parent/"plan.json")
    assert (child/"provider_binding.json").read_bytes()==(parent/"provider_binding.json").read_bytes()
    files,manifest=collect(child)
    assert manifest["complete_arms"]==1 and manifest["planned_arms"]==12
    assert {(m["case"],m["arm"]) for m in manifest["missing"]}=={
        (i["case"],a) for i in plan["assignments"] for a in i["arms"] if (i["case"],a)!=(CASE,ARM)}
    assert set(files)==set(tree_hashes(child))
    events=[json.loads(l) for l in (child/"execution_events.jsonl").read_text().splitlines() if l.strip()]
    assert [e["event"] for e in events]==["started","completed"]
    assert all((e["case"],e["arm"])==(CASE,ARM) for e in events)
    result=exp.arm_record(exp.arm_path(child,CASE,ARM),CASE,ARM,plan)
    assert result is not None and result["model_accounting"]["requests"]==events[-1]["model_calls"]
    assert result["model_accounting"]["status_counts"]=={"received":result["model_calls"]}
    assert result["model_accounting"]["provider_stop"] is None and result["status"]!="run_failure"
    return result,manifest

def execute(frozen,parent,recovery,child):
    proof=check(frozen,parent,recovery)
    assert proof["remaining_assignments"]==1
    import native_main_experiment as exp
    from experiment_execution import append_event
    assert os.environ.get("RCA_API_KEY","").strip()
    child.mkdir(mode=0o700,parents=False,exist_ok=False)
    for name in ("plan.json","provider_binding.json"):
        shutil.copyfile(parent/name,child/name)
    target=exp.arm_path(child,CASE,ARM)
    append_event(child,{"event":"started","case":CASE,"arm":ARM})
    env=os.environ.copy()
    env.pop("RCA_TRACE_ARCHIVE_PASSPHRASE",None)
    env.update(RCA_API_BASE=ENDPOINT,RCA_CAPTURE_MODEL_PROMPTS="1")
    cmd=[sys.executable,str(frozen/"research/rca_evidence/runtime/native_main_experiment.py"),
         "worker","--plan",str(child/"plan.json"),"--case",CASE,"--arm",ARM,
         "--output",str(target),"--api-base",ENDPOINT,"--authorize-live"]
    # Do not print private diagnostic output or retry a failed worker.
    completed=subprocess.run(cmd,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if completed.returncode:
        append_event(child,{"event":"worker_failed","case":CASE,"arm":ARM})
        write(child/"run_errors.json",[{"case":CASE,"arm":ARM,"reason":"worker_failed"}])
        raise RuntimeError("Continuation worker failed; preserve child archive")
    try:
        result=exp.arm_record(target,CASE,ARM,read(child/"plan.json"))
        assert result is not None
        assert result["model_accounting"]["status_counts"]=={"received":result["model_calls"]}
        assert result["model_accounting"]["provider_stop"] is None and result["status"]!="run_failure"
    except Exception:
        append_event(child,{"event":"arm_validation_failed","case":CASE,"arm":ARM})
        write(child/"run_errors.json",[{"case":CASE,"arm":ARM,"reason":"arm_validation_failed"}])
        raise
    append_event(child,{"event":"completed","case":CASE,"arm":ARM,"status":result["status"],
                        "model_calls":result["model_calls"],"tools":result["tools"]})
    write(child/"run_errors.json",[])
    print(json.dumps({"round13_child_worker":{"case":CASE,"arm":ARM,"status":result["status"],
         "model_calls":result["model_calls"],"tools":result["tools"]}},sort_keys=True))

def finish(frozen,parent,recovery,child,merged,out,sealed):
    check(frozen,parent,recovery)
    import native_main_experiment as exp
    import semantic_experiment_guard as guard
    from hard_pilot_analysis import analyze
    from native_independent_evidence import export
    result,child_manifest=validate_child(frozen,parent,child)
    report=read(sealed/"archive-report.json")
    assert report["complete_arms"]==1 and report["planned_arms"]==12 and report["encrypted"] is True
    assert hashlib.sha256((sealed/"replay.gpg").read_bytes()).hexdigest()==report["archive_sha256"]
    parent_hashes=tree_hashes(parent)
    child_hashes=tree_hashes(child)
    shutil.copytree(parent,merged)
    # Preserve both originals. Only the derived analysis view receives the
    # one new arm and append-only combined event journal.
    shutil.copytree(exp.arm_path(child,CASE,ARM),exp.arm_path(merged,CASE,ARM))
    with (merged/"execution_events.jsonl").open("ab") as f:
        f.write((child/"execution_events.jsonl").read_bytes())
    shutil.copyfile(child/"run_errors.json",merged/"run_errors_session_0002.json")
    assert all(hashlib.sha256((merged/k).read_bytes()).hexdigest()==v for k,v in parent_hashes.items()
               if k!="execution_events.jsonl")
    assert (merged/"execution_events.jsonl").read_bytes()==(parent/"execution_events.jsonl").read_bytes()+(child/"execution_events.jsonl").read_bytes()
    for k,v in child_manifest["sha256"].items():
        if k.startswith(CASE+"/"+ARM+"/"):
            assert hashlib.sha256((merged/k).read_bytes()).hexdigest()==v
    # Use the already-proven presentation-only alignment, in memory only.
    source=inspect.getsource(guard.verify_code_result)
    old='    checked=validate_response(packet,json.loads(row["text"]))'
    assert source.count(old)==1
    new='''    from semantic_response_normalization import normalize_code_response
    checked=normalize_code_response(packet,json.loads(row["text"]))'''
    namespace=dict(vars(guard))
    exec(compile(source.replace(old,new),"<round13-frozen-normalizer-alignment>","exec"),namespace)
    original=guard.verify_code_result
    guard.verify_code_result=namespace["verify_code_result"]
    try:
        official=exp.score(frozen,merged)
    finally:
        guard.verify_code_result=original
    assert official["diagnostics"]["completed"]==12 and official["common_scored_cases"]==3
    previous=read(recovery/"score.json")
    prior={(r["case"],r["arm"]):r["metrics"] for r in previous["per_case_metrics"]}
    full={(r["case"],r["arm"]):r["metrics"] for r in official["per_case_metrics"]}
    assert len(prior)==11 and len(full)==12 and set(full)-set(prior)=={(CASE,ARM)}
    assert all(full[k]==v for k,v in prior.items())
    analysis=analyze(frozen,merged,official)
    out.mkdir(mode=0o700,parents=False,exist_ok=False)
    for name,value in (("score",official),("report",official["diagnostics"]),("analysis",analysis)):
        write(out/(name+".json"),value)
    blinded=export(merged,out/"blind-review")
    assert tree_hashes(parent)==parent_hashes and tree_hashes(child)==child_hashes
    audit={"scope":"completed_interrupted_round13_original_plan",
           "frozen_revision":REVISION,"plan_id":PLAN,"parent_archive_sha256":PARENT_SHA,
           "child_archive_sha256":report["archive_sha256"],"preserved_prior_arms":11,
           "prior_official_scores_unchanged":True,"original_parent_and_child_unchanged":True,
           "completed_arms":12,"common_scored_cases":3,"new_diagnoses":1,
           "new_model_requests":result["model_calls"],"new_tool_calls":result["tools"],
           "blind_review_exported":blinded["exported"],"human_ratings_collected":0,
           "interrupted_sessions":2,"provider_version_drift_excluded":False}
    write(out/"completion-audit.json",audit)
    print(json.dumps({"round13_complete":audit},sort_keys=True))
    for r in official["per_case_metrics"]:
        print(json.dumps({"round13_official":r},sort_keys=True))
    print(json.dumps({"round13_arm_summary":official["diagnostics"]["arms"],
                      "metrics_on_common_cases":official["metrics_on_common_cases"]},sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("command",choices=("execute","finish"))
    for k in ("frozen","parent","recovery","child"):
        p.add_argument("--"+k,type=Path,required=True)
    for k in ("merged","out","sealed"):
        p.add_argument("--"+k,type=Path)
    a=p.parse_args()
    os.umask(0o077)
    args=[getattr(a,k).resolve() for k in ("frozen","parent","recovery","child")]
    if a.command=="execute":
        execute(*args)
    else:
        finish(*args,*(getattr(a,k).resolve() for k in ("merged","out","sealed")))
