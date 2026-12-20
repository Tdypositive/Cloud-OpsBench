"""Offline accounting on authenticated native journals. Never print prompts or code."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from shared_output_protocol import AUTO_MARKER
from source_polling import locations


def read(p):
    return json.loads(p.read_text())


def measure(prompts, receipts):
    counts = Counter()
    known = {}
    seen = set()
    for r in receipts:
        if r["tool"] != "GetSourceCode" or r["step"] >= 0:
            continue
        assert r["step"] not in known
        known[r["step"]] = r
    counts["auto_sources"] = len(known)
    for prompt in prompts:
        counts["diagnostic_chars"] += len(prompt)
        if AUTO_MARKER not in prompt:
            continue
        data = json.loads(prompt.rsplit(AUTO_MARKER,1)[1])
        refs = set()
        for r in data:
            if r["tool"] != "GetSourceCode":
                continue
            ref = r["ref"]
            assert ref not in refs and ref in known
            refs.add(ref)
            record = known[ref]
            assert record["arguments"] == r["arguments"]
            raw = r["observation"]
            assert sha256(raw.encode()).hexdigest()==record["observation_sha256"]
            size = len(json.dumps(raw,ensure_ascii=False))-2
            counts["serialized_source_chars"] += size
            counts["source_deliveries"] += 1
            if ref in seen:
                counts["repeat_chars"] += size
                counts["repeat_deliveries"] += 1
            if locations(dict(text=raw,path=r["arguments"]["file_path"],ref=ref)):
                counts["polling_sources_shown"] += 1
            seen.add(ref)
    counts["not_displayed"] = len(known.keys()-seen)
    return counts


def identity(rows):
    if not isinstance(rows,list) or not rows or rows[0].get("rank")!=1:
        return None
    p=rows[0]
    return (p["root_cause"],p["fault_object"])


def summarize(path):
    trace=read(path/"trace.json")
    result=read(path/"result.json")
    events=read(path/"reviews.json") if (path/"reviews.json").exists() else []
    observations=read(path/"observations.json") if (path/"observations.json").exists() else []
    journal=[json.loads(line) for line in (path/"model.jsonl").read_text().splitlines()]
    for row in journal:
        assert sha256(row["prompt"].encode()).hexdigest()==row["prompt_sha256"]
    numbered={a["model_call"] for e in events for a in e.get("review_attempts",[])
              if type(a.get("model_call")) is int}
    diagnostics=[r for r in journal if r["round"] not in numbered
                 and r.get("request_kind")!="performance_semantic_shadow"]
    assert len(diagnostics)==len(trace["steps"])
    prompts=[]
    for r,step in zip(diagnostics,trace["steps"],strict=True):
        if r["status"]=="received":
            assert step["prompt"]==r["prompt"]
            prompts.append(r["prompt"])
    d=measure(prompts,observations)
    d["diagnostic_calls"]=len(prompts)
    d["events"]=len(events)
    d["submit_count"]=0
    final=identity(result["predictions"])
    for step in trace["steps"]:
        if step.get("action_name")!="Submit":
            continue
        d["submit_count"]+=1
        submitted=identity((step.get("action_input") or {}).get("top_3_predictions"))
        d["submitted_known"]+=int(submitted is not None)
        d["submitted_matches_final"]+=int(bool(submitted and submitted==final))
    for event in events:
        if event.get("selective_stop"):
            from semantic_experiment_guard import verify_selective
            from asrs_selective import REUSE
            verify_selective(path,event,result)
            d["verified_stops"]+=1
            if event["selective_stop"]["reason"]==REUSE:
                d["replayed_abstain_to_accept"]+=1
                review=event["performance_semantic_shadow"]
                d["reviewed_files"]+=review["reviewed_source_count"]
                d["unknown_files"]+=review["unknown_source_count"]
                d["code_preferred"]+=int(review["comparative_verdict"]=="code_more_supported")
                d["pressure_preferred"]+=int(review["comparative_verdict"]=="resource_pressure_more_supported")
        draft=identity((event.get("draft") or {}).get("top_3_predictions"))
        d["draft_known"]+=int(draft is not None)
        d["draft_matches_final"]+=int(bool(draft and draft==final))
        d["accepted"]+=int(event.get("decision")=="accept")
    d["semantic_calls"]=sum(row.get("request_kind")=="performance_semantic_shadow" for row in journal)
    d["semantic_input_tokens"]=sum(row["usage"]["prompt_tokens"] for row in journal
        if row.get("request_kind")=="performance_semantic_shadow" and row.get("usage"))
    return d


if __name__=="__main__":
    root=Path(sys.argv[1])
    plan=read(root/"plan.json")
    assert plan["plan_id"]=="1eb375b6c9bc973906203b65a6388ce0f5a8c76a27b2a122fead72b180bc5d75"
    for row in plan["assignments"]:
        for arm in row["arms"]:
            path=root/row["case"]/arm
            if (path/"trace.json").exists():
                print("DELIVERY",row["case"],arm,json.dumps(summarize(path),sort_keys=True))
