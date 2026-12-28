"""Audit the interrupted six-review probe and freeze only undispatched requests.

The parent probe's requests, responses and scores remain immutable.
No dispatch, scoring or model credential is needed by this preflight.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

from round16_review_budget_probe import collect,digest,read
from round16_review_budget_execute import classify

PARENT_ID="b97c8a7d68881ff203aff0f0360a76df385b2b1581525c13a1b29ec1a1d3fbe0"
PARENT_ARCHIVE="cdcf0b6e02734dc9102a12f13222cd5295d82497463c434d512931184e256caf"
TIMEOUT=180

def jsonl(path):
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]

def check(root,runs,parent,export,out,revision):
    items=collect(root,runs)
    contract=read(parent/"contract.json")
    assert contract["probe_id"]==PARENT_ID
    assert digest({k:v for k,v in contract.items() if k!="probe_id"})==PARENT_ID
    assert contract["requests"]==[m for m,_ in items] and len(items)==6
    dispatch=jsonl(parent/"dispatch.jsonl")
    replies=jsonl(parent/"responses.jsonl")
    summaries=jsonl(export/"summary.jsonl")
    report=read(export/"report.json")
    assert len(dispatch)==len(replies)==len(summaries)==2
    assert report["recorded"]==2 and report["complete"]==report["valid"]==report["qualification_count"]==1
    assert report["probe_id"]==PARENT_ID
    for index,((meta,req),d,r,s) in enumerate(zip(items[:2],dispatch,replies,summaries,strict=True),1):
        assert d=={"index":index,"event":"started",**meta}
        assert r["index"]==s["index"]==index and r["request"]==req
        assert all(r[k]==s[k]==v for k,v in meta.items())
        assert digest(req)==meta["request_sha256"]
        packet=json.loads(req["messages"][0]["content"].rsplit("\n",1)[1])
        lead=read(runs/meta["case"]/meta["arm"]/"reviews.json")[-1]["lead_candidate"]
        c=classify(packet,r,lead)
        assert all(s[k]==v for k,v in c.items())
        assert s["status"]==r["status"] and s["finish_reason"]==r.get("finish_reason")
    assert replies[0]["status"]=="received" and replies[0]["finish_reason"]=="stop"
    assert replies[1]["status"]=="unknown_dispatch"
    cause=replies[1].get("cause")
    assert isinstance(cause,str) and cause.isidentifier()
    remaining=[{"index":i,**m} for i,(m,_) in enumerate(items,1) if i>2]
    assert [x["index"] for x in remaining]==[3,4,5,6]
    manifest={"schema":1,"purpose":"continue_only_unstarted_review_budget_requests",
        "revision":revision,"parent_probe_id":PARENT_ID,"parent_archive_sha256":PARENT_ARCHIVE,
        "parent_attempted_indices":[1,2],"parent_failure_cause":cause,
        "requests":remaining,"planned_new_requests":4,
        "model":"qwen3.8-flash","temperature":0.0,"max_completion_tokens":16384,
        "thinking_parameter":"omitted","provider_timeout_seconds":TIMEOUT,
        "parent_timeout_seconds":60,"automatic_retries":0,
        "parent_response_sha256":sha256((parent/"responses.jsonl").read_bytes()).hexdigest(),
        "parent_dispatch_sha256":sha256((parent/"dispatch.jsonl").read_bytes()).hexdigest(),
        "no_new_diagnoses":True,"historical_results_unchanged":True}
    manifest["continuation_id"]=digest(manifest)
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open("x",encoding="utf-8") as f:
        json.dump(manifest,f,indent=2,sort_keys=True)
    print(json.dumps({"review_resume_preflight":manifest,"new_model_requests":0},sort_keys=True),flush=True)
    return manifest

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("root","runs","parent","export","out"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--revision",required=True)
    a=p.parse_args()
    check(a.root.resolve(),a.runs.resolve(),a.parent.resolve(),a.export.resolve(),a.out.resolve(),a.revision)
