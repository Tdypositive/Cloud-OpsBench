"""Run the frozen paired semantic experiment with explicit global authorization.

Rotate arm order across items to reduce systematic time/order effects.
Journal each attempted dispatch; stop the whole experiment on fatal provider
rejection rather than spending the rest of the request budget. No retries,
automatic continuation, native Agent execution, or evaluation-label access.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

from adapters import model_client, model_configuration
from experiment_execution import model_accounting
import model_runtime
from performance_semantic_review import review_prompt
from semantic_comparison_ablation import ARMS, verify_design
from semantic_comparison_cohort import load, verified_manifest, write
from semantic_comparison_run import classify

FATAL_HTTP={400,401,403,404,429}


def preflight(cohort, views, design_id, max_requests, review_tokens):
    design=verify_design(cohort,views)
    if design["design_id"]!=design_id:
        raise ValueError("Explicit design ID does not match")
    parent=verified_manifest(cohort)
    items=[i for i in parent["items"] if i["status"]=="ready_for_semantic_review"]
    planned=len(items)*len(ARMS)
    if not items or type(max_requests) is not int or max_requests!=planned:
        raise ValueError("Global cap must match the full paired request count")
    if type(review_tokens) is not int or review_tokens<=0:
        raise ValueError("Invalid completion token cap")
    # Load all validated projections before first dispatch, so missing or
    # changed on-disk packets cannot cause an unfair partially prepared run.
    schedule=[]
    for index,item in enumerate(items):
        order=ARMS[index%len(ARMS):]+ARMS[:index%len(ARMS)]
        for arm in order:
            packet=load(views/arm/"packets"/(item["item_id"]+".json"))
            schedule.append((arm,item["item_id"],packet))
    return design,schedule


def run(cohort, views, output, sdk, *, design_id, max_requests, review_tokens):
    design,schedule=preflight(cohort,views,design_id,max_requests,review_tokens)
    output.mkdir(parents=True,exist_ok=False)
    write(output/"plan.json",{"design_id":design_id,"views":design["views"],
        "planned":len(schedule),"max_requests":max_requests,"review_tokens":review_tokens,
        "model":model_runtime.MODEL,"temperature":model_runtime.TEMPERATURE,
        "order":"rotate_arms_by_frozen_item_index"})
    per_arm=len(schedule)//len(ARMS)
    models={}
    for arm in ARMS:
        dest=output/arm
        (dest/"attempts").mkdir(parents=True)
        write(dest/"plan.json",{"manifest_id":design["views"][arm],"planned":per_arm,
            "max_requests":per_arm,"review_tokens":review_tokens,
            "model":model_runtime.MODEL,"temperature":model_runtime.TEMPERATURE})
        models[arm]=model_runtime.BudgetModel(sdk,SimpleNamespace(max_steps=per_arm,
            finished=False,stop_reason=None),dest/"model.jsonl")
    responses={arm:{} for arm in ARMS}
    counts={arm:Counter() for arm in ARMS}
    fatal=None
    attempted=0
    events=output/"execution.jsonl"
    def event(row):
        with events.open("a",encoding="utf-8") as handle:
            handle.write(json.dumps(row,sort_keys=True)+"\n")
    for arm,key,packet in schedule:
        if attempted>=max_requests:
            raise RuntimeError("Global budget exhausted")
        attempted+=1
        event({"event":"started","dispatch":attempted,"arm":arm,"item_id":key,
               "packet_id":packet["packet_id"]})
        row=models[arm].request_semantic(review_prompt(packet),packet["packet_id"],review_tokens)
        status,parsed=classify(packet,row)
        if row["status"]=="received":
            responses[arm][key]=parsed
        counts[arm][status]+=1
        record={"item_id":key,"packet_id":packet["packet_id"],"request_round":row["round"],
                "dispatch":attempted,"status":status,"provider_status":row["status"]}
        write(output/arm/"attempts"/(key+".json"),record)
        event({"event":"completed","arm":arm,**record})
        if row["status"]=="api_rejected" and row.get("http_status") in FATAL_HTTP:
            fatal={"http_status":row["http_status"],"dispatch":attempted}
            break
    accounts={}
    for arm in ARMS:
        dest=output/arm
        write(dest/"responses.json",{"manifest_id":design["views"][arm],"responses":responses[arm]})
        account=model_accounting(dest/"model.jsonl")
        if len(models[arm].records)!=(account["requests"] or 0):
            raise RuntimeError("Arm request accounting mismatch")
        accounts[arm]=account
        write(dest/"summary.json",{"planned":per_arm,"counts":dict(counts[arm]),"accounting":account})
    if sum(a["requests"] or 0 for a in accounts.values())!=attempted:
        raise RuntimeError("Global request accounting mismatch")
    result={"design_id":design_id,"planned":len(schedule),"attempted":attempted,
            "not_attempted":len(schedule)-attempted,"provider_stop":fatal,
            "arms":{arm:{"counts":dict(counts[arm]),"accounting":accounts[arm]} for arm in ARMS},
            "scope":"independent_paired_comparison_not_native_agent_acceptance"}
    write(output/"summary.json",result)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort",type=Path,required=True)
    parser.add_argument("--views",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--design-id",required=True)
    parser.add_argument("--max-requests",type=int,required=True)
    parser.add_argument("--review-tokens",type=int,default=2048)
    parser.add_argument("--model",required=True)
    parser.add_argument("--temperature",type=float,default=model_runtime.TEMPERATURE)
    parser.add_argument("--api-base")
    parser.add_argument("--qwen",action="store_true")
    parser.add_argument("--authorize-live",action="store_true")
    args=parser.parse_args()
    if not args.authorize_live:
        parser.error("Live inference requires explicit --authorize-live")
    if args.output.exists():
        parser.error("Output already exists; automatic retry/resume is prohibited")
    preflight(args.cohort,args.views,args.design_id,args.max_requests,args.review_tokens)
    model_configuration(args)
    with model_client(args,SimpleNamespace(model_module=model_runtime)) as sdk:
        result=run(args.cohort,args.views,args.output,sdk,design_id=args.design_id,
                   max_requests=args.max_requests,review_tokens=args.review_tokens)
    print(json.dumps(result,sort_keys=True))
    if result["provider_stop"] is not None:
        raise SystemExit(2)


if __name__=="__main__":
    main()
