"""Strict recorded-response replay of real CDEA and combined trajectories.

The exact original prompt is a prerequisite for returning a recorded model
response. Stop at the first changed prompt, never force the archived
response onto a changed request. This exercises the actual native harness,
planner, snapshot tools and stop hooks without contacting a provider.
Use a fresh process per arm and a temporary output directory. No ground
truth, new scoring, raw text or original archive mutation.
"""
import argparse
from contextlib import redirect_stdout,redirect_stderr
from hashlib import sha256
from io import StringIO
from inspect import signature
from unittest.mock import patch
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import traceback

ARMS={"native_cdea","native_cdea_asrs"}
FRONTIER="## CDEA current investigation options\n"
THOUGHT="Identical reasoning text to Step "

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def digest(text):
    return sha256(text.encode()).hexdigest()

class Boundary(BaseException):
    """Propagate through model adapters which catch ordinary Exceptions."""

def one(root,runs,case,arm,source_round,target_round):
    sys.path.insert(0,str(root/"research/rca_evidence/runtime"))
    from native_treatment import execute
    from diagnostic_isolation_probe import metadata_canary,guarded_completion,verify_isolation
    plan=read(runs/"plan.json")
    path=runs/case/arm
    assert arm in ARMS and any(x["case"]==case and arm in x["arms"] for x in plan["assignments"])
    original=read(path/"result.json")
    journal=[json.loads(x) for x in (path/"model.jsonl").read_text().splitlines() if x.strip()]
    assert len(journal)==original["model_calls"]
    assert all(r["status"]=="received" and isinstance(r["text"],str)
        and digest(r["prompt"])==r["prompt_sha256"] for r in journal)
    matched=0
    boundary=None
    recovery_attempts=[]
    competition_attempts=[]
    plan_attempts=[]
    acquisition_events=[]
    from native_cdea_acquisition import NativeCDEA
    original_advance=NativeCDEA.advance
    def observe_advance(self,remaining_models):
        before=len(self.records)
        result=original_advance(self,remaining_models)
        rows=[]
        for record in self.records[before:]:
            read=record.get("read") or {}
            receipt=read.get("receipt") or {}
            if read.get("status")=="read":
                assert receipt in self.ledger.entries
                rows.append({"tool":receipt["tool"],"ref":receipt["step"],"status":receipt["status"],"trigger":record.get("trigger"),"observed_basis":bool((record.get("selected_basis") or {}).get("basis_refs"))})
        if rows:
            acquisition_events.append({"after_model_requests":matched,"reads":rows})
        return result
    import asrs_obstacles,asrs_competition_plan,snapshot_read_plan
    original_plan=snapshot_read_plan.snapshot_read_plan
    def observe_plan(evaluated,proposed,*args,**kwargs):
        plan,wire=original_plan(evaluated,proposed,*args,**kwargs)
        selected=plan.get("selected")
        groups=[g for g in plan.get("candidate_read_sets",[])
                if selected is not None and selected in g.get("read_signatures",[])
                and g.get("within_budget")]
        by_id={c.identity:(c,i) for c,i in evaluated}
        selected_groups=[]
        for g in groups:
            c,i=by_id[g["candidate"]]
            selected_groups.append({"is_lead":c.identity==proposed,
                "same_object_as_lead":c.identity.partition("@")[2]==proposed.partition("@")[2],
                "conditions":dict(c.conditions),
                "material_indication":asrs_competition_plan.has_material_indication(c,i),
                "read_scope":g.get("read_scope"),
                "condition_targets":g.get("condition_targets",[])})
        plan_attempts.append({"after_model_requests":matched,
            "selected_tool":wire["tool"] if wire else None,
            "selected_groups":selected_groups,
            "partial_competition_assessment":bool((plan.get("competition_gaps") or {}).get("partial_lead_assessment")),
            "eligible_material_rival_count":len((plan.get("competition_gaps") or {}).get("eligible_rivals",[]))})
        return plan,wire
    original_discrimination=asrs_obstacles.code_discrimination
    original_competition=asrs_competition_plan.competition_gaps
    def observe_discrimination(ledger,candidate,info,review,gate,plan,**kwargs):
        result=original_discrimination(ledger,candidate,info,review,gate,plan,**kwargs)
        recovery_attempts.append({"after_model_requests":matched,
            "review_verdict":(review or {}).get("comparative_verdict"),
            "source_indications":len((review or {}).get("code_indications",[])),
            "offered_channels":sorted({r["tool"] for r in result[2]}) if result else [],
            "existing_scoped_channels":sorted({e["tool"] for e in ledger.entries
                if e["tool"]=="GetAlerts" or (e["tool"] in {"GetRecentLogs","GetErrorLogs"}
                and e["args"].get("namespace")==ledger.namespace
                and e["args"].get("service_name")==candidate.identity.partition("@app/")[2])}),
            "previous_recovery_keys":len(kwargs["used"])})
        return result
    def observe_competition(*args,**kwargs):
        report=original_competition(*args,**kwargs)
        competition_attempts.append({"after_model_requests":matched,
            "active":bool(report.get("active")),
            "partial_assessment":bool(report.get("partial_lead_assessment")),
            "eligible_rivals":len(report.get("eligible_rivals",[])),
            "observed_material_candidates":len(report.get("additional_material_candidates",[])),
            "reason":report.get("reason")})
        return report
    def completion(**kwargs):
        nonlocal matched,boundary
        prompt=kwargs["messages"][0]["content"]
        assert kwargs["model"]==plan["model"] and kwargs["temperature"]==plan["temperature"]
        if matched>=len(journal):
            boundary={"kind":"extra_request","request":matched+1}
            raise Boundary()
        r=journal[matched]
        if prompt!=r["prompt"]:
            boundary={"kind":"different_prompt","request":matched+1,
                "old_chars":len(r["prompt"]),"new_chars":len(prompt),
                "old_frontier":FRONTIER in r["prompt"],"new_frontier":FRONTIER in prompt,
                "old_thought_reference":THOUGHT in r["prompt"],"new_thought_reference":THOUGHT in prompt,
                "old_semantic_request":r.get("request_kind")=="performance_semantic_shadow"}
            raise Boundary()
        matched+=1
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=r["text"]),
            finish_reason=r["finish_reason"])],usage=SimpleNamespace(
                prompt_tokens=r["usage"]["prompt_tokens"],completion_tokens=r["usage"]["completion_tokens"],
                model_dump=lambda **_:r["usage"]),model=r["model"],id=r["response_id"])
    result=None
    os.environ["RCA_CAPTURE_MODEL_PROMPTS"]="1"
    with TemporaryDirectory(prefix="strict-real-response-replay-") as tmp:
        out=Path(tmp)/"arm"
        # Never export original or replayed prompts via tool stdout.
        with redirect_stdout(StringIO()),redirect_stderr(StringIO()):
            with metadata_canary(root/"benchmark"/case) as isolation:
                sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
                    create=guarded_completion(completion,isolation))))
                try:
                    with patch.object(asrs_obstacles,"code_discrimination",observe_discrimination), patch.object(asrs_competition_plan,"competition_gaps",observe_competition), patch.object(snapshot_read_plan,"snapshot_read_plan",observe_plan), patch.object(NativeCDEA,"advance",observe_advance):
                        options={"shared_output_protocol":plan.get("shared_output_protocol",False)} if "shared_output_protocol" in signature(execute).parameters else {}
                        result=execute(root,case,out,cdea=True,asrs=arm=="native_cdea_asrs",
                            settings=plan["settings"],model=plan["model"],temperature=plan["temperature"],
                            qwen=plan["qwen"],sdk=sdk,**options)
                except Boundary:
                    assert boundary is not None
            verify_isolation(isolation)
        if boundary is None:
            assert result is not None and matched==len(journal)
            assert result==original, "Completed replay result differs"
            assert read(out/"ledger.json")==read(path/"ledger.json"), "Completed replay ledger differs"
            assert read(out/"observations.json")==read(path/"observations.json"), "Completed replay observations differ"
            keys=("step_id","thought","action_type","action_name","action_input","observation","error")
            stable=lambda p:[{k:s.get(k) for k in keys} for s in read(p)["steps"]]
            assert stable(out/"trace.json")==stable(path/"trace.json"), "Completed replay action trajectory differs"
        record={"case":case,"arm":arm,"source_round":source_round,"target_round":target_round,
            "expected_requests":len(journal),"exact_matched_requests":matched,"completed_identically":boundary is None,
            "first_boundary":boundary,"recovery_attempts":recovery_attempts,"competition_attempts":competition_attempts,"plan_attempts":plan_attempts,"acquisition_events":acquisition_events,"new_provider_requests":0,"historical_archive_unchanged":True}
        if source_round==target_round:
            assert boundary is None, "Same-revision reproduction failed"
        return record

def main(old,new,runs,source_round,out):
    plan=read(runs/"plan.json")
    rows=[]
    for target,root in ((source_round,old),(16,new)):
        for assignment in plan["assignments"]:
            for arm in assignment["arms"]:
                if arm not in ARMS:
                    continue
                args=[sys.executable,str(Path(__file__).resolve()),"one","--root",str(root),
                    "--runs",str(runs),"--case",assignment["case"],"--arm",arm,
                    "--source-round",str(source_round),"--target-round",str(target)]
                child=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=180)
                if child.returncode:
                    print(json.dumps({"strict_replay_failed":{"case":assignment["case"],"arm":arm,
                        "source_round":source_round,"target_round":target,"returncode":child.returncode,
                        "safe_error":child.stderr.strip().splitlines()[-1][:180] if child.stderr else "none"}}),flush=True)
                    raise RuntimeError("Replay child failed")
                row=json.loads(child.stdout)
                rows.append(row)
                print(json.dumps({"strict_replay":row},sort_keys=True),flush=True)
    assert len(rows)==12
    out.parent.mkdir(parents=True,exist_ok=True)
    report={"scope":"cdea_exact_request_replay_until_changed_prompt_not_new_model_counterfactual",
        "source_round":source_round,"replays":len(rows),"identical_completions":sum(r["completed_identically"] for r in rows),
        "new_provider_requests":0,"rows":rows}
    out.write_text(json.dumps(report,indent=2,sort_keys=True))
    print(json.dumps({"strict_replay_summary":{k:v for k,v in report.items() if k!="rows"}},sort_keys=True),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="mode",required=True)
    a=sub.add_parser("one")
    for k in ("root","runs"):
        a.add_argument("--"+k,type=Path,required=True)
    for k in ("case","arm"):
        a.add_argument("--"+k,required=True)
    for k in ("source-round","target-round"):
        a.add_argument("--"+k,type=int,required=True)
    a=sub.add_parser("all")
    for k in ("old","new","runs","out"):
        a.add_argument("--"+k,type=Path,required=True)
    a.add_argument("--source-round",type=int,required=True)
    a=p.parse_args()
    try:
        if a.mode=="one":
            print(json.dumps(one(a.root.resolve(),a.runs.resolve(),a.case,a.arm,a.source_round,a.target_round)))
        else:
            main(a.old.resolve(),a.new.resolve(),a.runs.resolve(),a.source_round,a.out.resolve())
    except Exception as e:
        traceback.print_tb(e.__traceback__)
        sys.exit("Strict replay failed: "+type(e).__name__)
