"""Freeze a separate review-only pilot from the six actual truncated requests.

Never replace historical replies or score the counterfactual as a completed
diagnosis. The dispatch manifest contains identities and hashes, not prompts,
source, labels, credentials or draft truth.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

PARENT="4e2bc54bebee6c5fa861d98b720ffcff0330c25ade5066de14b52bc29b97343a"
PLAN="24d2a824836ecee2db402c23cef523ccf303226e52e3d64314531989636e0b47"

def read(path):
    return json.loads(path.read_bytes())

def digest(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()

def collect(root,runs):
    sys.path.insert(0,str(root/"research/rca_evidence/runtime"))
    from code_semantic_review import review_prompt
    from performance_semantic_review import digest as packet_digest
    from review_execution_policy import review_parameters
    from experiment_execution import bind_endpoint
    plan=read(runs/"plan.json")
    assert plan["plan_id"]==PLAN and plan["temperature"]==0 and plan["qwen"] is False
    bind_endpoint(runs,"https://dashscope.aliyuncs.com/compatible-mode/v1",resume=True)
    items=[]
    for a in plan["assignments"]:
        for arm in a["arms"]:
            if arm not in {"native_asrs","native_cdea_asrs"}:
                continue
            case=a["case"]
            path=runs/case/arm
            if not (path/"result.json").is_file():
                continue
            journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
            events=read(path/"reviews.json")
            found=[r for r in journal if r.get("request_kind")=="performance_semantic_shadow" and r.get("finish_reason")=="length"]
            assert len(found)==1
            r=found[0]
            assert r["status"]=="received" and r["model"]==plan["model"]
            prompt=r["prompt"]
            assert sha256(prompt.encode()).hexdigest()==r["prompt_sha256"]
            packet=json.loads(prompt.rsplit("\n",1)[1])
            assert packet["schema"] in {"code_comparison_v2","code_source_hypothesis_v1"}
            assert packet["packet_id"]==r["packet_id"]==packet_digest({k:v for k,v in packet.items() if k!="packet_id"})
            assert review_prompt(packet)==prompt
            assert events[-1]["performance_semantic_shadow"]["request_round"]==r["round"]
            assert events[-1]["performance_semantic_shadow"]["status"]=="semantic_review_incomplete_response"
            assert events[-1]["decision"]=="abstain"
            request=review_parameters({"model":plan["model"],"temperature":0.0,
                "messages":[{"role":"user","content":prompt}],
                "max_completion_tokens":16384,"response_format":{"type":"json_object"},
                "extra_body":{"enable_thinking":False}},plan["model"],False)
            assert "extra_body" not in request and "enable_thinking" not in request and "thinking_budget" not in request
            meta={"case":case,"arm":arm,"original_request_round":r["round"],
                "prompt_sha256":r["prompt_sha256"],"packet_id":packet["packet_id"],"packet_schema":packet["schema"],
                "source_count":len(packet["sources"]),"effect_count":len(packet["effects"]),
                "original_finish_reason":"length","request_sha256":digest(request)}
            items.append((meta,request))
    assert len(items)==6
    assert len({(x["case"],x["arm"]) for x,_ in items})==6
    return items

def freeze(root,runs,out,revision):
    items=collect(root,runs)
    contract={"schema":1,"purpose":"independent_review_output_budget_development_probe",
        "revision":revision,"parent_plan":PLAN,"parent_archive_sha256":PARENT,
        "model":"qwen3.8-flash","temperature":0.0,"max_completion_tokens":16384,
        "thinking_parameter":"omitted","provider_timeout_seconds":60,"automatic_retries":0,
        "requests":[m for m,_ in items],"planned_review_requests":6,
        "maximum_output_tokens":98304,"no_diagnostic_or_tool_calls":True,
        "metrics":["finish_reason","response_schema_valid","reasoning_tokens","completion_tokens","comparative_verdict"],
        "historical_results_unchanged":True}
    contract["probe_id"]=digest(contract)
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open("x",encoding="utf-8") as f:
        json.dump(contract,f,sort_keys=True,indent=2)
    print(json.dumps({"review_budget_probe_preflight":contract,"new_model_requests":0},sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("root","runs","out"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--revision",required=True)
    a=p.parse_args()
    freeze(a.root.resolve(),a.runs.resolve(),a.out,a.revision)
