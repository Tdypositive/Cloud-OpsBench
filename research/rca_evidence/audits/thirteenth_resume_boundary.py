"""Fail-closed continuation of the single unstarted round-13 assignment.

The frozen worker is unchanged. An existing paid attempt is never retried.
The original encrypted archive remains the parent record. New traces are
stored as a separately sealed child archive before any scoring.
"""
import argparse
import json
from hashlib import sha256
from pathlib import Path
import sys

CASE="boutique/codedefect/91"
ARM="native_cdea"
PLAN="66514e06c45917d9b56290200353abb9541c60cf6d0ae2d5e33e5ee8a16127ff"
REVISION="c5fd7e93b89b493b8328535d45bf871266323368"
PARENT_SHA="9dedd817bd4192dc98cb980142a0365fc4c68e5d721e32a17d1797b4bd91d96c"
ENDPOINT="https://dashscope.aliyuncs.com/compatible-mode/v1"

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def check(frozen,runs,recovery):
    sys.path.insert(0,str(frozen/"research/rca_evidence/runtime"))
    import native_main_experiment as exp
    from experiment_execution import started_pairs,bind_endpoint
    plan=exp.verify_plan(frozen,read(runs/"plan.json"))
    assert plan["plan_id"]==PLAN and plan["code_revision"]==REVISION
    manifest=read(runs/"archive-manifest.json")
    hashes={p.relative_to(runs).as_posix():sha256(p.read_bytes()).hexdigest()
            for p in runs.rglob("*") if p.is_file() and p.name!="archive-manifest.json"}
    assert hashes==manifest["sha256"] and len(hashes)==91
    assert manifest["complete_arms"]==11 and manifest["planned_arms"]==12
    planned=[(i["case"],a) for i in plan["assignments"] for a in i["arms"]]
    assert len(planned)==12 and planned[-1]==(CASE,ARM)
    started=started_pairs(runs)
    assert started==set(planned[:-1])
    events=[json.loads(l) for l in (runs/"execution_events.jsonl").read_text().splitlines() if l.strip()]
    assert [(e["case"],e["arm"]) for e in events if e["event"]=="started"]==planned[:-1]
    assert [(e["case"],e["arm"]) for e in events if e["event"]=="completed"]==planned[:-2]
    assert events[-1]["event"]=="arm_validation_failed"
    assert (events[-1]["case"],events[-1]["arm"])==planned[-2]
    assert [(x["case"],x["arm"]) for x in manifest["missing"]]==[(CASE,ARM)]
    assert not exp.arm_path(runs,CASE,ARM).exists()
    bind_endpoint(runs,ENDPOINT,resume=True)
    audit=read(recovery/"recovery-audit.json")
    assert audit["validated_arms"]==11 and audit["new_model_requests"]==0
    assert audit["original_data_and_traces_unchanged"] and audit["plan_id"]==PLAN
    assert audit["normalization_witness"]["all_runtime_fields_match"]
    assert audit["unstarted_arms"]==[{"case":CASE,"arm":ARM}]
    result={"frozen_revision":REVISION,"plan_id":PLAN,"parent_archive_sha256":PARENT_SHA,
            "parent_verified_files":len(hashes),"previous_started_arms":len(started),
            "case":CASE,"arm":ARM,"remaining_assignments":1,"same_endpoint":True,
            "max_new_model_requests":plan["settings"]["models"],
            "max_new_tool_calls":plan["settings"]["tools"],"paid_requests":0}
    print(json.dumps({"round13_resume_preflight":result},sort_keys=True))
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("frozen","runs","recovery","out"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    value=check(a.frozen.resolve(),a.runs.resolve(),a.recovery.resolve())
    with a.out.open("x",encoding="utf-8") as f:
        json.dump(value,f,sort_keys=True,indent=2)
