"""Quantify actual model-request growth and held-draft behavior; no model calls.
Only numeric and controlled categories are exported, never journal content.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def main(runs,structural,out):
    audit=read(structural)
    records=[]
    for old in audit["rows"]:
        case,arm=old["case"],old["arm"]
        path=runs/case/arm
        journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
        events=read(path/"reviews.json") if arm!="native_baseline" else []
        trace=read(path/"trace.json")
        numbered={a["model_call"] for e in events for a in e.get("review_attempts",[]) if type(a.get("model_call")) is int}
        diag=[r for r in journal if r["round"] not in numbered and r.get("request_kind")!="performance_semantic_shadow"]
        assert len(diag)==len(trace["steps"])
        assert len(journal)==old["models"]
        rounds=[]
        for step,r in zip(trace["steps"],diag,strict=True):
            assert step["prompt"]==r["prompt"]
            usage=r.get("usage") or {}
            prompt=r["prompt"]
            rounds.append({"step":step["step_id"],"request_round":r["round"],
                "action_type":step.get("action_type") if step.get("action_type") in {"tool","invalid","internal","submit"} else "other",
                "input_tokens":usage.get("prompt_tokens"),"output_tokens":usage.get("completion_tokens"),
                "prompt_chars":len(prompt),
                "held_feedback":("## ASRS held-draft obligations" in prompt or "## ASRS diagnostic feedback" in prompt),
                "cdea_feedback":"## CDEA investigation progress" in prompt,
                "automatic_observation_section":"## Recorded CDEA automatic observations" in prompt})
        size=[r["input_tokens"] for r in rounds if type(r["input_tokens"]) is int]
        tail=rounds[len(rounds)//2:]
        held=[e for e in events if e.get("decision")=="continue"]
        row={"case":case,"arm":arm,"status":old["status"],"JRA":old["metrics"]["JRA"],
             "diagnostic_rounds":len(diag),"total_requests":len(journal),
             "first_diagnostic_input_tokens":size[0] if size else None,
             "last_diagnostic_input_tokens":size[-1] if size else None,
             "max_diagnostic_input_tokens":max(size) if size else None,
             "diagnostic_input_tokens":sum(size),"missing_diagnostic_usage":len(rounds)-len(size),
             "second_half_diagnostic_input_tokens":sum(r["input_tokens"] for r in tail if type(r["input_tokens"]) is int),
             "held_events":len(held),"continued_with_native_investigation":sum("native_continuation" in e for e in held),
             "held_feedback_requests":sum(r["held_feedback"] for r in rounds),
             "cdea_feedback_requests":sum(r["cdea_feedback"] for r in rounds),
             "exact_repeated_receipts":old["exact_repeated_receipts"],
             "automatic_reads":old["automatic_reads"],"request_groups":old["request_groups"],"rounds":rounds}
        records.append(row)
        print(json.dumps({"eleventh_request_growth":{k:v for k,v in row.items() if k!="rounds"}},sort_keys=True))
        if row["max_diagnostic_input_tokens"] is not None and row["max_diagnostic_input_tokens"]>=30000:
            print(json.dumps({"eleventh_large_context_rounds":{"case":case,"arm":arm,"rounds":rounds}},sort_keys=True))
    out.write_text(json.dumps({"scope":"observed_request_growth_not_causal_attribution","new_model_requests":0,"rows":records},indent=2,sort_keys=True))
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("runs","structural","out"):
        p.add_argument("--"+arg,type=Path,required=True)
    a=p.parse_args()
    main(a.runs,a.structural,a.out)
