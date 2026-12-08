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


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--manifest-id",required=True)
    parser.add_argument("--max-requests",type=int,required=True)
    parser.add_argument("--review-tokens",type=int,default=2048)
    parser.add_argument("--model",required=True)
    parser.add_argument("--api-base")
    parser.add_argument("--temperature",type=float,default=0.0)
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
