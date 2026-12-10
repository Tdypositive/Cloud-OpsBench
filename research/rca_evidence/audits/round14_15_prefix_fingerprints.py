"""Compare matched round 14/15 real model request prefixes using hashes only.

No new model or tool requests. Compare exact original request text, actual
provider response text, parsed action, observation, and prefix receipts.
Matching settings and prompt do not establish matching backend state.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def digest(v):
    return sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def audit(runs,aggregate,out,round_no):
    plan=read(runs/"plan.json")
    assert plan==read(aggregate/"plan.json")
    official=read(aggregate/"score.json")
    assert official["common_scored_cases"]==3
    keys={(a["case"],arm) for a in plan["assignments"] for arm in a["arms"]}
    assert len(keys)==12
    result=[]
    for case,arm in sorted(keys):
        path=runs/case/arm
        trace=read(path/"trace.json")
        events=read(path/"reviews.json") if arm!="native_baseline" else []
        numbered={a["model_call"] for e in events for a in e.get("review_attempts",[]) if type(a.get("model_call")) is int}
        journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
        diagnostics=[r for r in journal if r["round"] not in numbered and r.get("request_kind")!="performance_semantic_shadow"]
        assert len(diagnostics)==len(trace["steps"])
        rows=[]
        for step,model in zip(trace["steps"],diagnostics,strict=True):
            prompt=model["prompt"]
            assert prompt==step["prompt"] and sha256(prompt.encode()).hexdigest()==model["prompt_sha256"]
            marker="## Recorded CDEA automatic observations\n"
            automatic=json.loads(prompt.rsplit(marker,1)[1]) if marker in prompt else []
            usage=model["usage"]
            rows.append({"step":step["step_id"],"prompt_sha256":model["prompt_sha256"],
              "response_sha256":sha256(model["text"].encode()).hexdigest(),
              "model":model.get("model"),"action":step.get("action_name"),
              "action_sha256":digest([step.get("action_type"),step.get("action_name"),step.get("action_input")]),
              "observation_sha256":digest([step.get("observation"),step.get("error")]),
              "automatic_count":len(automatic),"automatic_sha256":digest(automatic),
              "input_tokens":usage["prompt_tokens"],"output_tokens":usage["completion_tokens"],
              "frontier_visible":"## CDEA current investigation options\n" in prompt,
              "thought_reference_visible":"Identical reasoning text to Step " in prompt})
        record={"round":round_no,"case":case,"arm":arm,"rows":rows}
        result.append(record)
        print(json.dumps({"prefix_fingerprint":record},sort_keys=True),flush=True)
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps({"round":round_no,"settings":plan["settings"],"model":plan["model"],
        "temperature":plan["temperature"],"rows":result,"new_model_requests":0},sort_keys=True,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("runs","aggregate","out"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--round",type=int,required=True)
    a=p.parse_args()
    audit(a.runs,a.aggregate,a.out,a.round)
