"""Offline only. Check the approved study, archived model receipts and official scores."""
import json
import re
import shutil
import sys
from pathlib import Path
from collections import Counter
from tempfile import TemporaryDirectory

from branch_ledger import SELECT, paths, digest, fold, approval
from cdea_event_delivery import MARKER, TRIGGER
from cdea_node_probe import node_history
import native_main_experiment as n
from overnight_budget import billed_tokens


def check(value, message):
    if not value:
        raise ValueError(message)


def costs(case, arm, path, prompts, actual, blocks):
    """Compare fixed-answer renderings. No inference about the next free model response."""
    from shared_output_protocol import AUTO_MARKER
    frames=n.read(path/"result.json")["online_evidence"]["frames"]
    totals=Counter()
    tools=Counter()
    slim=[]
    for msg,frame,context in zip(prompts,frames,blocks,strict=True):
        update=frame["projection"]
        totals["state"]+=len(update.encode())
        totals["comparisons"]+=len(context.encode())
        if update or context:
            check(msg.count(update+context)==1,"Ambiguous CDEA projection")
            reduced=msg.replace(update+context,"",1)
        else:
            reduced=msg
        if AUTO_MARKER in msg:
            tail=msg.rsplit(AUTO_MARKER,1)[1]
            entries,end=json.JSONDecoder().raw_decode(tail)
            totals["tail_extra"]+=int(bool(tail[end:]))
            totals["auto_json"]+=len(tail[:end].encode())
            check(reduced.endswith(tail),"Changed original automatic observations")
            for r in entries:
                tools[r["tool"]]+=1
        if MARKER in msg:
            check(msg.rsplit(MARKER,1)[1]==reduced.rsplit(MARKER,1)[1],"Changed event block")
        slim.append(reduced)
    totals["fixed_byte_drop"]=sum(len(a.encode())-len(b.encode()) for a,b in zip(prompts,slim))
    check(totals["fixed_byte_drop"]==totals["state"]+totals["comparisons"],"Unexpected deletion")
    if arm=="native_baseline":
        totals["delta_after"]=sum(len(a.encode())-len(b.encode()) for a,b in zip(slim,actual))
    print("COST",case,arm,json.dumps(dict(totals=totals,automatic_appearances=tools)))


def audit(repo, out, pid, run):
    home=repo/paths(SELECT)
    read=n.read
    doc=read(home/"journal.json")
    fold(doc,read(home/"opening.json"),SELECT,doc["opening"])
    auth=read(home/"approvals"/(pid+".json"))
    registered=read(home/"activation.json")["authorized_plans"][pid]
    check(approval(auth,SELECT,pid)==registered["approval_sha256"],"Approval mismatch")
    frozen=read(home/"plans"/(pid+".json"))
    plan=read(out/"frozen-native-plan.json")
    check(frozen["study"]==plan and digest(frozen)==auth["plan_document_sha256"],"Plan mismatch")
    n.verify_plan(n.ROOT,plan)
    quiet=plan.get("quiet_placement",False)
    marker=MARKER
    if quiet:
        from cdea_quiet_placement import MARKER as marker, render, POLICY
    events=[e for e in doc["events"] if e["plan"]==pid]
    check(events and all(e["run"]==run for e in events),"Foreign run")
    paid={e["index"]:e for e in events if e["kind"]=="settle"}
    reserved={e["index"]:e for e in events if e["kind"]=="reserve"}
    check(set(paid)==set(reserved),"Incomplete reservation")
    check(len(paid)==len(list((out/"receipts").glob("*.json"))),"Unmatched receipts")
    pairs=[(a["case"],arm) for a in plan["assignments"] for arm in a["arms"]]
    verified=set()
    rows={}
    for i,(case,arm) in enumerate(pairs):
        p=n.arm_path(out,case,arm)
        r=n.arm_record(p,case,arm,plan)
        calls=[json.loads(line) for line in (p/"model.jsonl").read_text().splitlines() if line.strip()] if (p/"model.jsonl").exists() else []
        if r is None:
            check(i==len(pairs)-1,"Unexpected partial arm")
            check(all(c.get("status")=="received" for c in calls),"Unexpected partial journal")
        else:
            check(len(calls)==r["model_calls"] and 0<len(calls)<=plan["settings"]["models"],"Invalid request count")
        debits=0
        for j,c in enumerate(calls):
            ix=i*plan["settings"]["models"]+j
            e=paid[ix]
            rec=read(out/"receipts"/(pid+"-"+str(ix)+".json"))
            check(rec["confirmed"]==e and rec["opening"]==doc["opening"] and rec["branch"]==SELECT,"Unbound charge")
            check(reserved[ix]["slot"]==auth["slots"][ix]==digest([plan["plan_id"],case,arm]),"Slot mismatch")
            check(e["receipt"]==digest([c["model"],c["response_id"]]) and e["debit"]==billed_tokens(c["usage"]),"Usage or response mismatch")
            verified.add(ix)
            debits+=e["debit"]
        if r is None:
            print("PARTIAL",case,arm,len(calls),sum(c["usage"]["total_tokens"] for c in calls),debits)
            continue
        steps=read(p/"trace.json")["steps"]
        views=[idx for idx,s in enumerate(steps,1) if marker in s["prompt"]]
        events=[]
        if arm=="native_cdea":
            obs={o["step"]:o["observation"] for o in read(p/"observations.json")}
            for a in read(p/"advice.json"):
                if quiet:
                    check(a.get("trigger")==POLICY,"Unexpected policy")
                    entry=(a.get("read") or {}).get("receipt")
                    if entry and entry["args"].get("resource_type") in ("node","nodes"):
                        event=node_history(obs[entry["step"]],entry["args"]["name"])
                        events.append([a["source_step"],event["status"]])
                        if a.get("packet"):
                            packet=a["packet"]
                            check(packet["node_transition"]==event and event["status"]=="toward_disabled"
                                  and entry["step"] in packet["source_steps"]
                                  and packet["node_observed"]==entry["args"]["name"]
                                  and render(packet) in calls[a["source_step"]]["prompt"],
                                  "Unbound event or prompt")
                    else:
                        check(not a.get("packet"),"Notice without node read")
                    continue
                if a.get("trigger")!=TRIGGER or not (a.get("read") or {}).get("receipt"):
                    continue
                entry=a["read"]["receipt"]
                events.append([a["source_step"],node_history(obs[entry["step"]],entry["args"]["name"])["status"]])
        else:
            check(not views,"Baseline received a treatment")
        text="\n".join(c.get("text") or "" for c in calls)
        shown=set(re.findall(r'E-\d+\.\d+',steps[-1]["prompt"])) if views else set()
        cites=sorted(shown.intersection(re.findall(r'E-\d+\.\d+',text)))
        account=r["model_accounting"]
        rows[case,arm]=dict(case=case,arm=arm,status=r["status"],tools=r["tools"],auto=r["automatic_reads"],
            calls=len(calls),input=account["input_tokens"],output=account["output_tokens"],tokens=account["total_tokens"],
            debit=debits,explicit_refs=len(cites),states_mentioned=len(set(re.findall(r'\bNode(?:Not)?Schedulable\b',text))),events=events,visible=views,actions=[s.get("action_name") or s.get("action_type") for s in steps])
    check(set(paid)==verified,"Missing archived requests")
    matched={c for c,a in pairs if all((c,b) in rows for b in plan["arms"])}
    for case in sorted(matched):
        def hashes(arm):
            path=n.arm_path(out,case,arm)/"model.jsonl"
            return [json.loads(l)["prompt_sha256"] for l in path.read_text().splitlines() if l.strip()]
        x,y=map(hashes,("native_baseline","native_cdea"))
        common=next((i for i,(a,b) in enumerate(zip(x,y)) if a!=b),min(len(x),len(y)))
        def prompts(arm):
            path=n.arm_path(out,case,arm)/"model.jsonl"
            return [json.loads(l)["prompt"] for l in path.read_text().splitlines() if l.strip()]
        baseline,treated=map(prompts,("native_baseline","native_cdea"))
        def strip_excerpt(message):
            if quiet:
                for a in read(n.arm_path(out,case,"native_cdea")/"advice.json"):
                    if a.get("packet"):
                        message=message.replace(render(a["packet"]),"",1)
                return message
            if MARKER not in message:
                return message
            lead,body=message.split(MARKER,1)
            _,end=json.JSONDecoder().raw_decode(body)
            return lead+body[end:]
        stripped=list(map(strip_excerpt,treated))
        remaining=next((i for i,(a,b) in enumerate(zip(baseline,stripped)) if a!=b),min(len(x),len(y)))
        shared_actions=[]
        for arm in ("native_baseline","native_cdea"):
            steps=read(n.arm_path(out,case,arm)/"trace.json")["steps"]
            shared_actions.append([(s.get("action_name"),s.get("action_input")) for s in steps if s.get("action_type")=="tool"])
        tools_same=shared_actions[0]==shared_actions[1]
        if quiet:
            def outputs(arm):
                trace=read(n.arm_path(out,case,arm)/"trace.json")
                return [s["raw_model_output"] for s in trace["steps"]]
            a,b=map(outputs,("native_baseline","native_cdea"))
            first=next((idx for idx,(u,v) in enumerate(zip(a,b),1) if u!=v),
                       min(len(a),len(b))+1 if len(a)!=len(b) else None)
            notices=rows[case,"native_cdea"]["visible"]
            print("ORDER",case,json.dumps(dict(first_output_difference=first,
                  first_notice=notices[0] if notices else None,
                  same_prior_outputs=bool(notices) and (first is None or first>=notices[0]),
                  same_prompt_before_insertion=bool(notices) and remaining>=notices[0])))
        print("PREFIX_LENGTH",case,json.dumps(dict(common=common,without_excerpt=remaining,
              full_match_without_excerpt=baseline==stripped,tools_same=tools_same,
              event_bytes=sum(len(t.encode())-len(u.encode()) for t,u in zip(treated,stripped)))))
    print("MATCHED",len(rows),len(paid),sum(x["debit"] for x in paid.values()),flush=True)
    if not quiet:
        replay_legacy(pairs, rows, out, read)
    # V2 stores the native plan under a different filename. Only copy it in this temporary workspace.
    shutil.copyfile(out/"frozen-native-plan.json",out/"plan.json")
    score=n.score(n.ROOT,out)
    check(score["common_scored_cases"]==len(matched),"Missing official score")
    from evaluation import extract_final_answer_payload, load_ground_truth, prediction_scores
    for line in score["per_case_metrics"]:
        case,arm=line["case"],line["arm"]
        r=rows[case,arm]
        trace=read(n.arm_path(out,case,arm)/"trace.json")
        _,cat,name=case.split("/")
        payload,_=extract_final_answer_payload(trace)
        preds=(payload or {}).get("top_3_predictions",[])
        truth=load_ground_truth(n.ROOT/"process-label/boutique"/cat,name)
        r["first_correct_rank"]=next((i for i,p in enumerate(preds,1) if prediction_scores([p],truth)["JRA"]==1),None)
        r.update({m:line["metrics"][m] for m in ("JRA","CA","FA","invalid_actions","MC")})
        if quiet:
            # Emit only mechanism identifiers from the diagnostic taxonomy.
            from asrs_scheduling import CAUSES
            lead=(preds or [{}])[0].get("root_cause")
            r["mechanism"]=lead if isinstance(lead,str) and lead in CAUSES else "other_or_absent"
            r["ECR"]=line["metrics"]["ECR"]
            r["EOC"]=line["metrics"]["EOC"]
        print("RESULT",json.dumps(r,sort_keys=True))
    for arm in plan["arms"]:
        group=[r for r in rows.values() if r["arm"]==arm and r["case"] in matched]
        print("TOTAL",arm,json.dumps({k:sum(r[k] for r in group) for k in ("JRA","CA","FA","tools","auto","calls","input","output","tokens","debit")}))
    print("PAIRS",dict(Counter((rows[c,"native_baseline"]["JRA"],rows[c,"native_cdea"]["JRA"]) for c in matched)))


def replay_legacy(pairs, rows, out, read):
    # Hold each actual response sequence fixed. This isolates prompt and tool deltas,
    # not the effect on later free-running model decisions.
    from node_event_wire import run as replay
    with TemporaryDirectory() as tmp:
        for i,(case,arm) in enumerate(pairs):
            if (case,arm) not in rows:
                continue
            source=n.arm_path(out,case,arm)
            history=[json.loads(l) for l in (source/"model.jsonl").read_text().splitlines() if l.strip()]
            answers=[m["text"] for m in history]
            actual=[m["prompt"] for m in history]
            if not all(isinstance(a,str) for a in answers):
                print("REPLAY_UNAVAILABLE",case,arm,"non-text response")
                continue
            before,none,t0,_=replay(case,answers,Path(tmp)/f"off-{i}",False)
            import cdea_prompt_context as context
            from unittest.mock import patch
            original=context.render_cdea_context
            blocks=[]
            def record(*args,**kwargs):
                result=original(*args,**kwargs)
                if kwargs.get("compact",True):
                    blocks.append(result)
                return result
            where=Path(tmp)/f"on-{i}"
            with patch.object(context,"render_cdea_context",record):
                after,events,t1,_=replay(case,answers,where,True)
            costs(case,arm,where,after,actual,blocks)
            check(not none,"Unexpected delivery when disabled")
            def byte_count(seq):
                return sum(len(s.encode()) for s in seq)
            print("REPLAY",case,arm,json.dumps(dict(identical=actual==after,
                baseline_to_old_bytes=byte_count(before)-byte_count(actual) if arm=="native_baseline" else None,
                event_path_bytes=byte_count(after)-byte_count(before),
                changed=[idx for idx,(a,b) in enumerate(zip(before,after),1) if a!=b],
                tool_delta=t1-t0,status=events)))


if __name__=="__main__":
    audit(Path(sys.argv[1]), Path(sys.argv[2]),sys.argv[3],sys.argv[4])
