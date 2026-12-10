"""Round 16 partial archive audit. No provider calls and no retry."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

REVISION="414c2d7b0828007a54031a78e3def81bd0a816a8"
PLAN="24d2a824836ecee2db402c23cef523ccf303226e52e3d64314531989636e0b47"
ENDPOINT="https://dashscope.aliyuncs.com/compatible-mode/v1"
def read(p): return json.loads(p.read_bytes())

def main(root,runs,aggregate,out):
    sys.path.insert(0,str(root/"research/rca_evidence/runtime"))
    import native_main_experiment as exp
    from experiment_execution import started_pairs,bind_endpoint
    from hard_pilot_analysis import analyze
    plan=exp.verify_plan(root,read(runs/"plan.json"))
    assert plan==read(aggregate/"plan.json") and plan["plan_id"]==PLAN and plan["code_revision"]==REVISION
    assert plan["temperature"]==0 and plan["qwen"] is False and plan["shared_output_protocol"] is True
    manifest=read(runs/"archive-manifest.json")
    assert manifest["planned_arms"]==48 and manifest["complete_arms"]==13
    hashes={p.relative_to(runs).as_posix():sha256(p.read_bytes()).hexdigest()
            for p in runs.rglob("*") if p.is_file() and p.name!="archive-manifest.json"}
    assert hashes==manifest["sha256"]
    official=exp.score(root,runs)
    assert official==read(aggregate/"score.json") and official["diagnostics"]==read(aggregate/"report.json")
    supplement=analyze(root,runs,official)
    assert supplement==read(aggregate/"analysis.json")
    events=[json.loads(l) for l in (runs/"execution_events.jsonl").read_text().splitlines() if l.strip()]
    planned=[(a["case"],arm) for a in plan["assignments"] for arm in a["arms"]]
    started=[(e["case"],e["arm"]) for e in events if e["event"]=="started"]
    completed=[(e["case"],e["arm"]) for e in events if e["event"]=="completed"]
    assert len(planned)==48 and started==completed==planned[:13]
    assert started_pairs(runs)==set(started) and events[-1]["event"]=="provider_halt"
    assert {(x["case"],x["arm"]) for x in manifest["missing"]}==set(planned[13:])
    assert all(not exp.arm_path(runs,c,a).exists() for c,a in planned[13:])
    bind_endpoint(runs,ENDPOINT,resume=True)
    metrics={(r["case"],r["arm"]):r["metrics"] for r in official["per_case_metrics"]}
    full={(r["case"],r["arm"]):r["supplementary_full_receipt_process"] for r in supplement["full_receipt_rows"]}
    rows=[]
    failures=[]
    for r in official["diagnostics"]["runs"]:
        c,a=r["case"],r["arm"]
        path=exp.arm_path(runs,c,a)
        journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
        assert len(journal)==r["model_calls"]
        for entry in journal:
            assert sha256(entry["prompt"].encode()).hexdigest()==entry["prompt_sha256"]
            if entry["status"]!="received":
                # Only fixed-schema diagnostic metadata; no raw prompts, exception text or credentials.
                failures.append({"case":c,"arm":a,"request":entry["round"],"status":entry["status"],
                    "cause":entry.get("cause"),"error_type":entry.get("error_type"),"http_status":entry.get("http_status"),
                    "request_kind":entry.get("request_kind","diagnostic"),"prompt_chars":len(entry["prompt"])})
        review=read(path/"reviews.json") if a!="native_baseline" else []
        result=read(path/"result.json")
        row={"case":c,"arm":a,"status":r["status"],"JRA":metrics[c,a]["JRA"],
             "CA":metrics[c,a]["CA"],"FA":metrics[c,a]["FA"],"official_process":{k:metrics[c,a][k] for k in ("MC","EOC","ECR")},
             "full_process":{k:full[c,a][k] for k in ("MC","EOC","ECR")},
             "model_calls":r["model_calls"],"tools":r["tools"],"automatic_reads":r["automatic_reads"],
             "accounting":r["model_accounting"],"review_decisions":dict(Counter(e.get("decision","unknown") for e in review)),
             "stop_reason":read(path/"trace.json").get("stop_reason"),
             "finish_reasons":dict(Counter(str(e.get("finish_reason")) for e in journal if e["status"]=="received"))}
        rows.append(row)
        print(json.dumps({"round16_partial_case":row},sort_keys=True),flush=True)
    assert len(rows)==13 and len(failures)==1
    assert rows and all(r["status"] in {"accept","abstain","run_failure","budget"} for r in rows)
    summary={"plan_id":PLAN,"revision":REVISION,"verified_files":len(hashes),"started":len(started),"archived":len(rows),
             "normal_results":sum(r["status"]!="run_failure" for r in rows),"never_started":len(planned)-len(started),
             "common_scored_cases":official["common_scored_cases"],"failures":failures,
             "terminal_draft_counts":official["terminal_draft_counts"],"score_exact":True,"supplement_exact":True,
             "same_endpoint":True,"new_model_requests":0,
             "remaining_assignments":[{"case":c,"arm":a} for c,a in planned[13:]],
             "max_new_model_requests":len(planned[13:])*plan["settings"]["models"],
             "max_new_tool_calls":len(planned[13:])*plan["settings"]["tools"]}
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps({"summary":summary,"rows":rows},sort_keys=True,indent=2))
    print(json.dumps({"round16_partial_audit":summary},sort_keys=True),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","runs","aggregate","out"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    main(a.root.resolve(),a.runs.resolve(),a.aggregate.resolve(),a.out)
