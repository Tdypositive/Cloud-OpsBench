"""Explicitly authorized, independent semantic comparison runner.

No diagnostic Agent or native stopping policy is executed. Inputs are the
frozen, verified cohort; the model receives only review_prompt(packet).
No label reads, retries, implicit resume or automatic scoring. Output is
private because the existing journal contains model responses.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

from adapters import model_client, model_configuration
import model_runtime
from semantic_comparison_cohort import verified_manifest, load, write
from performance_semantic_review import review_prompt, validate_response
from experiment_execution import model_accounting


def plan(cohort, manifest_id, max_requests, review_tokens):
    manifest=verified_manifest(cohort)
    if manifest["manifest_id"]!=manifest_id:
        raise ValueError("Explicit manifest ID does not match frozen input")
    ready=[i for i in manifest["items"] if i["status"]=="ready_for_semantic_review"]
    if not ready or type(max_requests) is not int or not len(ready)<=max_requests:
        raise ValueError("Request cap must fund the entire ready cohort")
    if type(review_tokens) is not int or review_tokens<=0:
        raise ValueError("Invalid completion token cap")
    return manifest,ready


def classify(packet,row):
    """Keep provider errors, malformed JSON and truncation distinct."""
    status=row["status"]
    parsed=None
    if status=="received":
        if row.get("finish_reason")!="stop":
            status="incomplete_response"
        else:
            try:
                parsed=json.loads(row.get("text"))
            except (TypeError,json.JSONDecodeError):
                pass
            checked=validate_response(packet,parsed)
            status=checked["comparative_verdict"] if checked else "invalid_response"
    return status,parsed


def execute(cohort, output, sdk, *, manifest_id, max_requests, review_tokens):
    manifest,ready=plan(cohort,manifest_id,max_requests,review_tokens)
    output.mkdir(parents=True,exist_ok=False)
    state=SimpleNamespace(max_steps=max_requests,finished=False,stop_reason=None)
    model=model_runtime.BudgetModel(sdk,state,output/"model.jsonl")
    # The plan contains no credentials or label data. The journal records
    # each attempted request even when the provider rejects it.
    write(output/"plan.json",{"manifest_id":manifest_id,"planned":len(ready),
        "max_requests":max_requests,"review_tokens":review_tokens,
        "model":model_runtime.MODEL,"temperature":model_runtime.TEMPERATURE})
    responses,counts={},Counter()
    (output/"attempts").mkdir()
    for item in ready:
        key=item["item_id"]
        packet=load(cohort/"packets"/(key+".json"))
        row=model.request_semantic(review_prompt(packet),packet["packet_id"],review_tokens)
        status,parsed=classify(packet,row)
        if row["status"]=="received":
            responses[key]=parsed
        counts[status]+=1
        write(output/"attempts"/(key+".json"),{"item_id":key,"packet_id":packet["packet_id"],
            "request_round":row["round"],"status":status,"provider_status":row["status"]})
    write(output/"responses.json",{"manifest_id":manifest["manifest_id"],"responses":responses})
    account=model_accounting(output/"model.jsonl")
    if account["requests"]!=len(ready) or len(model.records)!=len(ready):
        raise RuntimeError("Shared request accounting mismatch")
    result={"manifest_id":manifest_id,"planned":len(ready),"counts":dict(counts),"accounting":account,
            "scope":"independent_comparison_not_agent_accuracy_or_native_acceptance"}
    write(output/"summary.json",result)
    return result



def verified_attempt_rows(cohort, run_path):
    """Bind scoring to the actual recorded request and validated packet.

    Keep provider failures distinct from no attempt. The summary alone is
    insufficient, and a response bundle must not overwrite journal truth.
    """
    from hashlib import sha256
    manifest=verified_manifest(cohort)
    plan_data=load(run_path/"plan.json")
    bundle=load(run_path/"responses.json")
    if plan_data["manifest_id"]!=manifest["manifest_id"] or bundle["manifest_id"]!=manifest["manifest_id"]:
        raise ValueError("Run or response manifest mismatch")
    journal=run_path/"model.jsonl"
    records=[json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines() if line.strip()] if journal.is_file() else []
    if [r.get("round") for r in records]!=list(range(1,len(records)+1)):
        raise ValueError("Noncontiguous request journal")
    ready={i["item_id"]:i for i in manifest["items"] if i["status"]=="ready_for_semantic_review"}
    if plan_data["planned"]!=len(ready) or len(records)>plan_data["max_requests"]:
        raise ValueError("Run accounting exceeds declared plan")
    seen=set()
    responses={}
    results={}
    for path in sorted((run_path/"attempts").glob("*.json")):
        attempt=load(path)
        key=attempt["item_id"]
        rnd=attempt["request_round"]
        if (path.stem!=key or key not in ready or key in results or
                type(rnd) is not int or not 1<=rnd<=len(records) or rnd in seen):
            raise ValueError("Unknown, duplicate or unjournaled attempt")
        packet=load(cohort/"packets"/(key+".json"))
        row=records[rnd-1]
        if (attempt["packet_id"]!=packet["packet_id"] or row["packet_id"]!=packet["packet_id"]
                or row["prompt_sha256"]!=sha256(review_prompt(packet).encode()).hexdigest()
                or row["status"]!=attempt["provider_status"]):
            raise ValueError("Attempt receipt mismatch")
        status,parsed=classify(packet,row)
        if status!=attempt["status"]:
            raise ValueError("Attempt classification mismatch")
        if row["status"]=="received":
            responses[key]=parsed
        results[key]=status
        seen.add(rnd)
    if len(seen)!=len(records) or responses!=bundle["responses"]:
        raise ValueError("Incomplete or inconsistent request/response accounting")
    return [(item,results.get(item["item_id"],"not_attempted" if item["item_id"] in ready
                             else "input_unready")) for item in manifest["items"]]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--manifest-id",required=True)
    parser.add_argument("--max-requests",type=int,required=True)
    parser.add_argument("--review-tokens",type=int,default=2048)
    parser.add_argument("--model",required=True)
    parser.add_argument("--api-base")
    parser.add_argument("--temperature",type=float,default=model_runtime.TEMPERATURE)
    parser.add_argument("--qwen",action="store_true")
    parser.add_argument("--authorize-live",action="store_true")
    args=parser.parse_args()
    if not args.authorize_live:
        parser.error("Live inference requires explicit --authorize-live")
    if args.output.exists():
        parser.error("Output already exists; automatic retry/resume is prohibited")
    plan(args.cohort,args.manifest_id,args.max_requests,args.review_tokens)
    model_configuration(args)
    with model_client(args,SimpleNamespace(model_module=model_runtime)) as sdk:
        result=execute(args.cohort,args.output,sdk,manifest_id=args.manifest_id,
                       max_requests=args.max_requests,review_tokens=args.review_tokens)
    print(json.dumps(result,sort_keys=True))


if __name__=="__main__":
    main()
