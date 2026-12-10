"""Separate continuation of four undispatched review requests; immutable parent."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from round16_review_budget_probe import collect,digest,read
from round16_review_budget_resume import check,TIMEOUT,PARENT_ID

ENDPOINT="https://dashscope.aliyuncs.com/compatible-mode/v1"

def append(path,obj):
    with path.open("a",encoding="utf-8") as f:
        f.write(json.dumps(obj,ensure_ascii=False,sort_keys=True)+"\n")
        f.flush()
        os.fsync(f.fileno())

def classify(packet,entry,lead):
    from semantic_response_normalization import normalize_code_response
    from code_semantic_review import packet_qualification
    if entry["status"]!="received":
        return {"schema_valid":False,"qualification":None,"verdict":None,"reason":"provider_failure"}
    if entry["finish_reason"]!="stop":
        return {"schema_valid":False,"qualification":None,"verdict":None,"reason":"incomplete_response"}
    try:
        answer=json.loads(entry["text"])
    except (TypeError,ValueError):
        answer=None
    review=normalize_code_response(packet,answer)
    if review is None:
        return {"schema_valid":False,"qualification":None,"verdict":None,"reason":"invalid_response"}
    q=packet_qualification(packet,review,SimpleNamespace(identity=lead["root_cause"]+"@"+lead["fault_object"]))
    return {"schema_valid":True,"qualification":q,"verdict":review["comparative_verdict"],
            "review_status":review["status"],"reason":"validated_structure_not_causal_proof"}

def run(root,runs,parent,export,contract,out,marker,*,sdk=None):
    revision=subprocess.check_output(["git","-C",str(root),"rev-parse","HEAD"],text=True).strip()
    assert revision==contract["revision"]==marker["frozen_revision"]
    assert marker["continuation_id"]==contract["continuation_id"] and marker["planned_new_requests"]==4
    assert marker["authorize_paid_review_resume"] is True
    assert digest({k:v for k,v in contract.items() if k!="continuation_id"})==contract["continuation_id"]
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        checked=check(root,runs,parent,export,Path(tmp)/"continuation.json",revision)
        assert checked==contract
    items=collect(root,runs)
    items=[(index,meta,req) for index,(meta,req) in enumerate(items,1) if index in (3,4,5,6)]
    assert [{"index":i,**m} for i,m,_ in items]==contract["requests"]
    assert all(req["max_completion_tokens"]==16384 and req["temperature"]==0 for _,_,req in items)
    from openai import OpenAI,APIConnectionError,APIStatusError
    # Never read the historical scoring labels or pass the lead draft to the reviewer.
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    private=out/"private"
    private.mkdir(mode=0o700)
    (private/"contract.json").write_text(json.dumps(contract,sort_keys=True,indent=2))
    own=sdk is None
    if own:
        key=os.environ.pop("RCA_API_KEY","")
        assert key.strip()
        sdk=OpenAI(base_url=ENDPOINT,api_key=key,timeout=TIMEOUT,max_retries=0)
    summaries=[]
    try:
        for index,meta,req in items:
            assert digest(req)==meta["request_sha256"]
            append(private/"dispatch.jsonl",{"index":index,"event":"started",**meta})
            entry={"index":index,**meta,"request":req}
            try:
                response=sdk.chat.completions.create(**req)
                choice=response.choices[0] if response.choices else None
                entry.update(status="received",model=response.model,response_id=response.id,
                    finish_reason=choice.finish_reason if choice else None,text=choice.message.content if choice else None,
                    usage=response.usage.model_dump(mode="json") if response.usage else None)
            except APIStatusError as exc:
                entry.update(status="api_rejected",http_status=exc.status_code)
            except APIConnectionError as exc:
                entry.update(status="unknown_dispatch",cause=type(exc.__cause__).__name__)
            except Exception as exc:
                entry.update(status="run_failure",error_type=type(exc).__name__)
            append(private/"responses.jsonl",entry)
            packet=json.loads(req["messages"][0]["content"].rsplit("\n",1)[1])
            lead=read(runs/meta["case"]/meta["arm"]/"reviews.json")[-1]["lead_candidate"]
            classification=classify(packet,entry,lead)
            usage=entry.get("usage") or {}
            summary={"index":index,**meta,"status":entry["status"],"finish_reason":entry.get("finish_reason"),
                "model":entry.get("model"),"completion_tokens":usage.get("completion_tokens"),
                "reasoning_tokens":(usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                "prompt_tokens":usage.get("prompt_tokens"),"visible_chars":len(entry.get("text") or ""),
                **classification}
            summaries.append(summary)
            append(out/"summary.jsonl",summary)
            print(json.dumps({"review_resume_result":summary},sort_keys=True),flush=True)
            if entry["status"]!="received" or entry.get("model")!=contract["model"]:
                break
    finally:
        if own:
            sdk.close()
    result={"continuation_id":contract["continuation_id"],"parent_probe_id":PARENT_ID,"planned":4,"recorded":len(summaries),
        "complete":sum(x["finish_reason"]=="stop" for x in summaries),
        "valid":sum(x["schema_valid"] for x in summaries),
        "qualification_count":sum(bool((x.get("qualification") or {}).get("qualified")) for x in summaries),
        "no_new_diagnoses":True,"historical_results_unchanged":True}
    (out/"report.json").write_text(json.dumps(result,sort_keys=True,indent=2))
    print(json.dumps({"review_resume_report":result},sort_keys=True),flush=True)
    return result

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("root","runs","parent","export","contract","out","marker"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--authorize-live",action="store_true")
    a=p.parse_args()
    if not a.authorize_live:
        p.error("Explicit authorized review-only probe required")
    os.umask(0o077)
    run(a.root.resolve(),a.runs.resolve(),a.parent.resolve(),a.export.resolve(),read(a.contract),a.out.resolve(),read(a.marker))
