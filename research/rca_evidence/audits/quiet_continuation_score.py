"""Score the matched decision horizon. Never execute a new action or repair an answer."""
from collections import Counter
import json
import os
from pathlib import Path
import sys

from quiet_continuation import REPO, inputs, recover, need, sha, event
from quiet_decision_score import outcome, diagnostic, MARKER
from asrs_scheduling import CORDON, SELECTOR


def summarize(rows,bank,replies,parser,judge):
    need([r["prompt_sha256"] for r in replies]==[k for k,_ in bank[:len(replies)]],"Reply order changed")
    new={r["prompt_sha256"]:r for r in replies}
    slots={k:i for i,(k,_) in enumerate(bank,1)}
    details=[]
    totals={k:Counter() for k in ("a","b","b_matched","keep","a_to_b","b_to_keep")}
    for item in rows:
        row=item["row"]
        def grade(p):
            return judge(row["case"],p)
        def classify(reply):
            c=outcome(reply,row,grade,parser)
            if c["status"]=="invalid":
                c["diagnostic"]=diagnostic(reply,row,parser,grade)
            if reply is not None:
                parsed=parser.parse(reply.get("text") or "")
                c["event_in_reply"]=event(reply.get("text") or "")
                if c["status"] == "tool":
                    args=parsed.get("action_input") or {}
                    packet=json.JSONDecoder().raw_decode(row["msg"][len(MARKER):])[0]
                    c["describes_packet_node"]=(c["tool"]=="DescribeResource" and
                        args.get("resource_type")=="nodes" and args.get("name")==packet["node_observed"])
                    c["same_native_query"]=any(s["action_name"]==c["tool"] and s["action_input"]==args
                        for s in row.get("trace",{}).get("steps",[])[:3])
                if c["status"] in ("right","wrong"):
                    predictions=parsed["action_input"]["top_3_predictions"]
                    c["rank_mechanisms"]=[{CORDON:"cordon",SELECTOR:"selector"}.get(p["root_cause"],"other")
                                          for p in predictions]
                    c["rank_scores"]=[[int(g["CA"]),int(g["FA"])] for g in map(grade,predictions)]
            return c
        before={k:classify(reply) for k,reply in item["source"].items()}
        prompts=item["prompts"]
        final={}
        for k in ("a","b"):
            need((before[k]["status"] in ("right","wrong"))==(k not in prompts),"Stop disagreement")
            if k not in prompts:
                final[k]=dict(before[k],carried=True)
        for k,plain in prompts.items():
            h=sha(plain)
            final[k]=dict(classify(new.get(h)),slot=slots[h],carried=False)
        for k,c in final.items():
            totals[k][c["status"]]+=1
        totals["a_to_b"][final["a"]["status"]+"_"+final["b"]["status"]]+=1
        if "keep" in prompts:
            need(prompts["keep"]==prompts["b"]+row["msg"],"Unmatched retention")
            b,keep=final["b"]["status"],final["keep"]["status"]
            totals["b_matched"][b]+=1
            totals["b_to_keep"][b+"_"+keep]+=1
        same_symptom=None
        if all(c["status"]=="symptom" for c in before.values()):
            same_symptom=len({parser.parse(r["text"])["action_input"]["symptom_id"]
                              for r in item["source"].values()})==1
        details.append(dict(same_symptom=same_symptom,pair=item["pair"],history="right" if grade(row["history"])["JRA"] else "wrong",
                            prior_differences=row["prior_differences"],prefix=row["steps"],
                            decision4=before,transfer=item["info"],horizon5=final))
    usage=Counter()
    for reply in replies:
        u=reply["usage"]
        usage.update(tokens=u["total_tokens"],prompt=u["prompt_tokens"],output=u["completion_tokens"],
                     reasoning=u["completion_tokens_details"]["reasoning_tokens"])
    return dict(totals=totals,usage=usage,details=details)


def main():
    from quiet_continuation import FROZEN, COUNT, fingerprint
    tmp=Path(os.environ["RUNNER_TEMP"])
    rows,bank,payloads=inputs(tmp/"saved.tar.gz")
    need(len(payloads)==COUNT and fingerprint(payloads)==FROZEN,"Unexpected follow-up study")
    replies,accounting=recover(tmp/"event77.tar.gz",os.environ["RUN77"],os.environ["PLAN77"],77,bank,payloads)
    sys.path.insert(0,str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth,prediction_scores
    from runtime.core import OutputParser
    labels={case:load_ground_truth(REPO/"process-label/boutique"/case[0],case[1])
            for case in {x["row"]["case"] for x in rows}}
    need(all(g.get("fault_object") and g.get("root_cause") for g in labels.values()),"Label missing")
    result=summarize(rows,bank,replies,OutputParser(),lambda case,p:prediction_scores([p],labels[case]))
    if accounting["saved"]==accounting["settled"]:
        need(result["usage"]["tokens"]+result["usage"]["reasoning"]==accounting["settled_tokens"],"Usage drift")
    items=result.pop("details")
    result.update(accounting=accounting)
    for k,v in list(result.items())+[("pair"+str(x["pair"]),x) for x in items]:
        print("RESULT77",k,json.dumps(v,sort_keys=True,separators=(",",":")))


if __name__=="__main__":
    main()
