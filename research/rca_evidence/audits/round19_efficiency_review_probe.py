"""Freeze eight review requests on actual round 19 inputs; development only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
from performance_semantic_review import digest,local_comparison_context,review_prompt as cpu_prompt
from semantic_response_normalization import normalize_response
from focused_numbered_review import focused_prompt,compact_context,expand_observations
from merged_incident_review import prepare as merged_prepare,review_prompt as merged_prompt,validate_response as merged_validate
from asrs_incident_bounded_review import review_prompt as incident_prompt
from evidence_ledger import EvidenceLedger
from asrs_code_defect import code_conditions
from adapters import engine

SETTINGS={"model":"qwen3.8-flash","temperature":0,"max_completion_tokens":16384,
          "timeout_seconds":300,"max_retries":0,"thinking_parameter":"omitted"}
PARENT_RUN=48764168057
PARENT_PLAN="da046cfa2cdb8c0b7c9f061ed03de322d369a4dbed470af766264d9d78465a33"
MAXIMUM=8

def read(p):
    return json.loads(p.read_text())

def write(p,o):
    with p.open("x",encoding="utf-8") as f:
        json.dump(o,f,ensure_ascii=False,sort_keys=True,indent=2)

def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()

def original(j):
    assert j["status"]=="received" and j["finish_reason"]=="stop"
    assert sha(j["prompt"])==j["prompt_sha256"]
    return json.loads(j["prompt"].rsplit("\n",1)[-1])

def prepare(runs):
    from numbered_review import ReviewPacket
    assert read(runs/"plan.json")["plan_id"]==PARENT_PLAN
    selected=[]
    requests=[]
    def add(kind,case,arm,j,prompt,validate,baseline,packet_id):
        entry={"kind":kind,"case":case,"arm":arm,"old_rounds":[r["round"] for r in j],
            "old_prompt_hashes":[r["prompt_sha256"] for r in j],
            "old_total_tokens":sum(r["usage"]["total_tokens"] for r in j),
            "old_verdict":baseline,"packet_id":packet_id,"prompt_sha256":sha(prompt),
            "prompt_chars":len(prompt)}
        selected.append(entry)
        requests.append((prompt,validate))
    for p in sorted(runs.glob("boutique/*/*/native_*/reviews.json")):
        events=read(p)
        if not events: continue
        result=read(p.parent/"result.json")
        case,arm=result["case"],p.parent.name
        journal={r["round"]:r for r in (json.loads(l) for l in (p.parent/"model.jsonl").read_text().splitlines())}
        trace=read(p.parent/"trace.json")
        ledger=EvidenceLedger(trace["metadata"]["namespace"])
        for r in read(p.parent/"observations.json"):
            assert sha(r["observation"])==r["observation_sha256"]
            ledger.append(SimpleNamespace(step_id=r["step"],action_name=r["tool"],
                action_input=r["arguments"],observation=r["observation"],error=r["error"]))
        e=events[-1]
        if e.get("verification")=="bounded_incident_association_not_causal_proof":
            cand,info=code_conditions(ledger,e["lead_candidate"],observable=True)
            reach=e.get("post_discrimination_reachability") or e["native_gap_reachability"]
            packet=merged_prepare(ledger,cand,info,e["native_gate_before_semantic"],e["runtime_plan"],reach,
                symptom=trace["metadata"]["query"],strict_followups=e["strict_followups"])["packet"]
            assert packet is not None
            s=journal[e["performance_semantic_shadow"]["request_round"]]
            i=journal[e["bounded_incident_review"]["request_round"]]
            old=original(i)
            assert incident_prompt(old)==i["prompt"] and original(s)==packet["source_context"]==old["source_context"]
            for k in ("candidate","symptom","conditions","observations","incident_path_witnesses","limits"):
                assert packet[k]==old[k]
            def check(raw,packet=packet):
                return merged_validate(packet,raw)
            add("merged",case,arm,[s,i],merged_prompt(packet),check,json.loads(i["text"])["verdict"],packet["packet_id"])
        if e.get("native_gate_before_semantic") and e.get("review_attempts"):
            assert len(e["review_attempts"])==1 and not e["strict_followups"]
            j=journal[e["review_attempts"][0]["model_call"]]
            old=original(j)
            packet=ReviewPacket.from_draft(ledger,e["draft"])
            assert packet.prompt(old["question"],old["tools"])==j["prompt"]
            prior,error=packet.parse(j["text"],None)
            assert prior is not None and error is None and prior["verdict"]==e["verdict"]
            body=compact_context(old)
            assert expand_observations(body)==old["observations"]
            def check(raw,packet=packet):
                checked,error=packet.parse(json.dumps(raw,ensure_ascii=False),None)
                if checked is None or error is not None: return None
                return {"verdict":checked["verdict"],"candidate_id":checked["candidate_id"],
                    "evidence_count":len(checked["evidence"]),"lead_supported":checked["verdict"]=="supported" and checked["candidate_id"]==packet.lead}
            add("focused_final",case,arm,[j],focused_prompt(old),check,prior["verdict"],digest(body))
        seen=set()
        for j in journal.values():
            if j.get("request_kind")!="performance_semantic_shadow" or j.get("finish_reason")!="stop": continue
            old=original(j)
            if old.get("schema")!=2: continue
            assert cpu_prompt(old)==j["prompt"]
            prior=normalize_response(old,json.loads(j["text"]))
            assert prior is not None
            body={k:v for k,v in old.items() if k!="packet_id"}
            body["schema"]=3
            body["optional_context"]=local_comparison_context(body["optional_context"])
            packet=dict(body,packet_id=digest(body))
            if packet["packet_id"] in seen: continue
            seen.add(packet["packet_id"])
            def check(raw,packet=packet):
                r=normalize_response(packet,raw)
                return None if r is None else dict(r,verdict=r["comparative_verdict"])
            add("cpu",case,arm,[j],cpu_prompt(packet),check,prior["comparative_verdict"],packet["packet_id"])
    from collections import Counter
    assert Counter(r["kind"] for r in selected)=={"merged":2,"focused_final":4,"cpu":2}
    assert len({(r["kind"],r["case"],r["arm"]) for r in selected})==MAXIMUM
    body={"schema":1,"purpose":"review_efficiency_development_only_not_diagnosis",
        "revision":subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
        "parent_run_id":PARENT_RUN,"parent_plan_id":PARENT_PLAN,"offline_audit_run_id":48781739583,
        "settings":SETTINGS,"maximum_requests":MAXIMUM,"historical_results_unchanged":True,
        "analysis":{"structural_validity":"same original parser or versioned validator",
                    "comparison":"historical response and token usage; no held-out accuracy claim",
                    "negative_control_limitation":"four historical final inputs were supported; not a false acceptance evaluation",
                    "provider_failures":"stop on transport failure; no retries; archive all attempted requests"},
        "requests":selected}
    return dict(body,plan_id=digest(body)),requests

def live(plan,requests,output):
    from openai import OpenAI,APIStatusError,APIConnectionError
    key=os.environ.pop("RCA_API_KEY","")
    assert key.strip()
    output.mkdir(mode=0o700,parents=False,exist_ok=False)
    write(output/"plan.json",plan)
    summary=[]
    with OpenAI(api_key=key,base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
                timeout=SETTINGS["timeout_seconds"],max_retries=0) as sdk:
        for i,(assignment,(prompt,validate)) in enumerate(zip(plan["requests"],requests,strict=True),1):
            assert sha(prompt)==assignment["prompt_sha256"]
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
                    checked=validate(json.loads(row["text"]))
                except (TypeError,ValueError):
                    pass
            row["validation"]=checked
            write(output/f"response-{i}.json",row)
            record={"kind":assignment["kind"],"case":assignment["case"],"arm":assignment["arm"],"old_verdict":assignment["old_verdict"],"old_total_tokens":assignment["old_total_tokens"],"status":row["status"],"finish_reason":row.get("finish_reason"),
                "structurally_valid":checked is not None,"verdict":checked.get("verdict") if checked else None,
                "lead_supported":checked.get("lead_supported") if checked else None,
                "bounded_association":checked.get("eligible_for_bounded_decision_study") if checked else None,
                "usage":row.get("usage"),"official_result_changed":False,"native_acceptance_tested":False}
            summary.append(record)
            print(json.dumps({"review_probe":record},sort_keys=True),flush=True)
            if row["status"]!="received":
                break
    write(output/"summary.json",{"planned":MAXIMUM,"attempted":len(summary),"records":summary,
                                "historical_results_unchanged":True})
    # Qualification is not actual final acceptance; no further model calls.

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runs",type=Path,required=True)
    p.add_argument("--plan",type=Path,required=True)
    p.add_argument("--authorization",type=Path)
    p.add_argument("--output",type=Path)
    a=p.parse_args()
    with engine(ROOT):
        plan,requests=prepare(a.runs)
        if a.authorization is None:
            assert a.output is None
            write(a.plan,plan)
            print(json.dumps({"review_probe_freeze":plan,"new_model_requests":0},sort_keys=True))
        else:
            assert a.output is not None and read(a.plan)==plan
            m=read(a.authorization)
            assert m=={"schema":1,"authorize_paid_efficiency_review_probe":True,"revision":plan["revision"],
                       "plan_id":plan["plan_id"],"maximum_requests":MAXIMUM,"preflight_run_id":m["preflight_run_id"]}
            assert type(m["preflight_run_id"]) is int and m["preflight_run_id"]>0
            live(plan,requests,a.output)
