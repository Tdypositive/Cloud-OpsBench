"""Frozen contextual incident review validation; never changes historic diagnoses."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
from asrs_incident_bounded_review import index_packet,contextualize_packet,review_prompt,validate_response
from performance_semantic_review import digest

SETTINGS={"model":"qwen3.8-flash","temperature":0,"max_completion_tokens":16384,
          "timeout_seconds":300,"max_retries":0,"thinking_parameter":"omitted"}
PARENT_RUN=48743431107
PARENT_PLAN="4e37223221830ce626aa0461cebae1149f37016ccd277e63f96d03334cc5ec8a"

def read(p):
    return json.loads(p.read_text())

def write(p,o):
    with p.open("x",encoding="utf-8") as f:
        json.dump(o,f,ensure_ascii=False,sort_keys=True,indent=2)

def prepare(runs):
    assert read(runs/"plan.json")["plan_id"]==PARENT_PLAN
    selected=[]
    packets=[]
    for p in sorted(runs.glob("boutique/*/*/native_*/reviews.json")):
        journal=[json.loads(l) for l in (p.parent/"model.jsonl").read_text().splitlines() if l.strip()]
        for e in read(p):
            old=e.get("bounded_incident_review")
            if not isinstance(old,dict) or old.get("status")!="semantic_review_invalid_response":
                continue
            j=next(r for r in journal if r["round"]==old["request_round"])
            original=json.loads(j["prompt"].rsplit("\n",1)[-1])
            assert original["packet_id"]==old["packet_id"]==j["packet_id"]
            assert hashlib.sha256(j["prompt"].encode()).hexdigest()==j["prompt_sha256"]
            assert review_prompt(original)==j["prompt"]
            assert j["status"]=="received" and j["finish_reason"]=="stop"
            assert validate_response(original,json.loads(j["text"])) is None
            prior=index_packet(original)
            sources=[r for r in journal if r.get("packet_id")==original["source_packet_id"]
                     and r.get("request_kind")=="performance_semantic_shadow"]
            assert sources
            source=sources[-1]
            assert source["round"]<j["round"] and source["status"]=="received" and source["finish_reason"]=="stop"
            sp=json.loads(source["prompt"].rsplit("\n",1)[-1])
            from code_semantic_review import review_prompt as source_prompt,validate_response as validate_source
            assert source_prompt(sp)==source["prompt"]
            assert hashlib.sha256(source["prompt"].encode()).hexdigest()==source["prompt_sha256"]
            assert validate_source(sp,json.loads(source["text"])) is not None
            p2=contextualize_packet(original,sp)
            assert p2 is not None and p2["schema"]=="bounded_incident_review_v3"
            assert p2["source_context"]==sp and p2["observations"]==original["observations"]
            assert p2["incident_path_witnesses"]==prior["incident_path_witnesses"]
            assert p2["conditions"]==prior["conditions"] and p2["packet_id"]!=prior["packet_id"]
            selected.append({"case":read(p.parent/"result.json")["case"],"arm":p.parent.name,
                "old_request_round":j["round"],"old_packet_id":original["packet_id"],
                "packet_id":p2["packet_id"],"prompt_sha256":hashlib.sha256(review_prompt(p2).encode()).hexdigest(),
                "witness_count":len(p2["incident_path_witnesses"]),
                "source_files":len(sp["sources"]),"source_lines":sum(len(s["lines"]) for s in sp["sources"]),
                "previous_indexed_packet_id":prior["packet_id"]})
            packets.append(p2)
    assert len(selected)==2 and {r["arm"] for r in selected}=={"native_asrs","native_cdea_asrs"}
    assert len({r["packet_id"] for r in selected})==2
    body={"schema":1,"purpose":"contextual_finite_observation_review_development_only_not_diagnosis",
        "revision":subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
        "parent_run_id":PARENT_RUN,"parent_plan_id":PARENT_PLAN,"previous_probe_run_id":48756244973,
        "previous_probe_plan_id":"7c1e72747459623a357dead3938f01617e0e334936ad4a04d12954a5818fc657",
        "settings":SETTINGS,
        "maximum_requests":2,"historical_results_unchanged":True,"requests":selected}
    return dict(body,plan_id=digest(body)),packets

def live(plan,packets,output):
    from openai import OpenAI,APIStatusError,APIConnectionError
    key=os.environ.pop("RCA_API_KEY","")
    assert key.strip()
    output.mkdir(mode=0o700,parents=False,exist_ok=False)
    write(output/"plan.json",plan)
    summary=[]
    with OpenAI(api_key=key,base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
                timeout=SETTINGS["timeout_seconds"],max_retries=0) as sdk:
        for i,(assignment,packet) in enumerate(zip(plan["requests"],packets,strict=True),1):
            prompt=review_prompt(packet)
            row={"assignment":assignment,"prompt":prompt,"status":"unknown_dispatch"}
            # Do not retry or infer failure as evidence. Record each attempt before dispatch.
            write(output/f"attempt-{i}.json",{"assignment":assignment,"state":"started"})
            try:
                response=sdk.chat.completions.create(model=SETTINGS["model"],
                    messages=[{"role":"user","content":prompt}],temperature=SETTINGS["temperature"],
                    max_completion_tokens=SETTINGS["max_completion_tokens"],response_format={"type":"json_object"})
                choice=response.choices[0] if response.choices else None
                row.update(status="received",text=choice.message.content if choice else None,
                           finish_reason=choice.finish_reason if choice else None,
                           response_id=response.id,model=response.model,
                           usage=response.usage.model_dump(mode="json") if response.usage else None)
            except APIStatusError as exc:
                row.update(status="api_rejected",http_status=exc.status_code)
            except APIConnectionError as exc:
                row.update(status="unknown_dispatch",cause=type(exc.__cause__).__name__)
            except Exception as exc:
                row.update(status="run_failure",error_type=type(exc).__name__)
            checked=None
            if row["status"]=="received" and row["finish_reason"]=="stop" and row["model"]==SETTINGS["model"]:
                try:
                    checked=validate_response(packet,json.loads(row["text"]))
                except (TypeError,ValueError):
                    pass
            row["validation"]=checked
            write(output/f"response-{i}.json",row)
            record={"arm":assignment["arm"],"status":row["status"],"finish_reason":row.get("finish_reason"),
                "structurally_valid":checked is not None,"verdict":checked.get("verdict") if checked else None,
                "witness_count":len(checked.get("witness_ids",[])) if checked else 0,
                "material_alternative_present":json.loads(row["text"])["material_alternative_present"] if checked else None,
                "usage":row.get("usage"),"official_result_changed":False,"native_acceptance_tested":False}
            summary.append(record)
            print(json.dumps({"review_probe":record},sort_keys=True),flush=True)
            if row["status"]!="received":
                break
    write(output/"summary.json",{"planned":2,"attempted":len(summary),"records":summary,
                                "historical_results_unchanged":True})
    # Qualification is not actual final acceptance; no further model calls.

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runs",type=Path,required=True)
    p.add_argument("--plan",type=Path,required=True)
    p.add_argument("--authorization",type=Path)
    p.add_argument("--output",type=Path)
    a=p.parse_args()
    plan,packets=prepare(a.runs)
    if a.authorization is None:
        assert a.output is None
        write(a.plan,plan)
        print(json.dumps({"review_probe_freeze":plan,"new_model_requests":0},sort_keys=True))
    else:
        assert a.output is not None and read(a.plan)==plan
        m=read(a.authorization)
        assert m=={"schema":1,"authorize_paid_contextual_review_probe":True,"revision":plan["revision"],
                   "plan_id":plan["plan_id"],"maximum_requests":2,"preflight_run_id":m["preflight_run_id"]}
        assert type(m["preflight_run_id"]) is int and m["preflight_run_id"]>0
        live(plan,packets,a.output)
