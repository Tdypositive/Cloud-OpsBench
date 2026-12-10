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
                    result=execute(root,case,out,cdea=True,asrs=arm=="native_cdea_asrs",
                        settings=plan["settings"],model=plan["model"],temperature=plan["temperature"],
                        qwen=plan["qwen"],sdk=sdk)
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
            "first_boundary":boundary,"new_provider_requests":0,"historical_archive_unchanged":True}
        if source_round==target_round:
            assert boundary is None, "Same-revision reproduction failed"
        return record

def main(old,new,runs,source_round,out):
    plan=read(runs/"plan.json")
    rows=[]
    for target,root in ((14,old),(15,new)):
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
    report={"scope":"recorded_response_exact_request_replay_not_new_model_counterfactual",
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
