"""Read only. Verify the full launch, recover native decisions and score after replay."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import re
import shutil
import tarfile

from branch_ledger import SELECT, approval, digest, fold, need, paths
from branch_execution import native_spec
from cdea_quiet_placement import MARKER, render, node_history
from node_event_preflight import Fixture
from native_treatment import execute
from overnight_budget import billed_tokens
from shared_output_protocol import REMINDER
import native_main_experiment as n


def first_difference(left, right):
    for i,(a,b) in enumerate(zip(left,right),1):
        if a != b:
            return i
    return None if len(left)==len(right) else min(len(left),len(right))+1


def unpack(file, directory):
    with tarfile.open(file,"r:gz") as ar:
        members = ar.getmembers()
        need(sum(x.size for x in members)<500_000_000 and
             len({x.name for x in members})==len(members),"Archive bounds")
        for x in members:
            p = Path(x.name)
            need(p.parts and p.parts[0]=="v2-run" and ".." not in p.parts and
                 (x.isfile() or x.isdir()), "Unsafe archive member")
            if x.isfile():
                dest=directory/p
                dest.parent.mkdir(exist_ok=True,parents=True)
                with dest.open("xb") as f:
                    shutil.copyfileobj(ar.extractfile(x),f)
    return directory/"v2-run"


def request_id(run,pid,index,slot,study,prompt,arm):
    # Original run.py builds a float. The treatment passes the stored number unchanged.
    temperature=float(study["temperature"]) if arm=="native_baseline" and not study.get("state_summary_pair") else study["temperature"]
    payload=dict(model=study["model"],messages=[dict(role="user",content=prompt)],
                 temperature=temperature,max_tokens=study["settings"]["diagnostic_tokens"])
    return digest([SELECT,run,pid,slot,index,payload])


def check_run(out, home, pid, run, *, phase=79):
    need(phase in (79, 81, 94, "100.3"), "Unexpected native study")
    def read(key):
        return n.read(home/(key+".json"))
    act,opening,doc=map(read,("activation","opening","journal"))
    fold(doc,opening,SELECT,act["opening_sha256"])
    a,plan=read("approvals/"+pid),read("plans/"+pid)
    study=n.read(out/"frozen-native-plan.json")
    need(approval(a,SELECT,pid)==act["authorized_plans"][pid]["approval_sha256"]
         and digest(plan)==a["plan_document_sha256"] and plan["phase"]==phase
         and plan["study"]==study and study["plan_id"]==a["study_id"]
         and study["shared_output_protocol"] and bool(study.get("quiet_placement"))==(phase==79)
         and bool(study.get("gap_guidance"))==(phase==81)
         and bool(study.get("evidence_guidance"))==(phase in (94, "100.3"))
         and bool(study.get("address_guidance"))==(phase=="100.3")
         and bool(study.get("state_summary_pair"))==(phase=="100.3")
         and not study.get("retain_after_symptom") and not study["qwen"],"Study mismatch")
    limit,seq,slots=native_spec(n,n.ROOT,study)
    need(slots==a["slots"] and len(slots)==a["calls"]==320,"Assignment mismatch")
    events=[e for e in doc["events"] if e["plan"]==pid]
    need(events and events[0]["approval"]==a and all(e["run"]==run for e in events),"Launch identity")
    reserved={e["index"]:e for e in events if e["kind"]=="reserve"}
    paid={e["index"]:e for e in events if e["kind"]=="settle"}
    bound=set()
    data={}
    for i,(case,arm) in enumerate(seq):
        where=n.arm_path(out,case,arm)
        rec=n.arm_record(where,case,arm,study)
        if rec is None:
            continue
        calls=[json.loads(x) for x in (where/"model.jsonl").read_text().splitlines()]
        trace=n.read(where/"trace.json")
        steps=trace["steps"]
        cost=0
        for j,(step,call) in enumerate(zip(steps,calls,strict=True)):
            index=i*limit+j
            e,hold=paid[index],reserved[index]
            saved=n.read(out/"receipts"/(pid+"-"+str(index)+".json"))
            need(saved["confirmed"]==e and saved["branch"]==SELECT and saved["opening"]==doc["opening"]
                 and e["receipt"]==digest([call["model"],call["response_id"]])
                 and billed_tokens(call["usage"])==e["debit"],"Receipt mismatch")
            need(step["prompt"]==call["prompt"] and step["raw_model_output"]==call["text"]
                 and step["prompt"].endswith(REMINDER) and hold["slot"]==slots[index]
                 and hold["request"]==e["request"]==request_id(run,pid,index,slots[index],study,step["prompt"],arm),
                 "Request identity")
            bound.add(index)
            cost+=e["debit"]
        data[case,arm]=(where,rec,calls,trace,cost)
    debt=sum(e["debit"] for e in paid.values())
    held=(len(reserved)-len(paid))*a["reserve"]
    need(debt+held<=a["batch_cap"] and (len(data)!=len(seq) or set(paid)==set(reserved)==bound),
         "Unexpected settlement")
    account=dict(reserved=len(reserved),settled=len(paid),charged=debt,held=held,
                 bound_complete=len(bound),outside_completed=sorted(set(paid)-bound))
    return study,seq,data,account


def replay(case,arm,study,steps):
    """Condition on each actual response sequence. Only local benchmark tools are used."""
    with TemporaryDirectory() as d,redirect_stdout(StringIO()):
        path=Path(d)/"fixed"
        offline=Fixture([s["raw_model_output"] for s in steps])
        execute(n.ROOT,case,path,cdea=True,asrs=False,settings=study["settings"],
                model=study["model"],temperature=study["temperature"],qwen=False,sdk=offline,
                shared_output_protocol=True,quiet_placement=True)
        played=n.read(path/"trace.json")["steps"]
        advice=n.read(path/"advice.json")
        packets={r["source_step"]+1:render(r["packet"]) for r in advice if r.get("packet")}
        need(len(played)==offline.calls==len(steps),"Replay horizon drift")
        for i,(source,dest) in enumerate(zip(steps,played),1):
            extra=packets.get(i,"") if arm=="native_baseline" else ""
            need(source["prompt"][:-len(REMINDER)]+extra+REMINDER==dest["prompt"]
                 and source["raw_model_output"]==dest["raw_model_output"],"Fixed response drift")
        tools=n.read(path/"result.json")["tools"]
        return dict(visible=sorted(packets),tools=tools)

def compare(a,b):
    def tool_rows(steps):
        return [(s["action_name"],s["action_input"],s["observation"]) for s in steps if s["action_type"]=="tool"]
    tools,other=map(tool_rows,(a,b))
    diff=dict(first_text=first_difference([x["raw_model_output"] for x in a],[x["raw_model_output"] for x in b]),
              first_prompt=first_difference([x["prompt"] for x in a],[x["prompt"] for x in b]),
              first_non_submit_action=first_difference(*[
                  [(x.get("action_name"),x.get("action_input")) for x in rows if x["action_type"]!="submit"]
                  for rows in (a,b)]),
              first_tool_args=first_difference([x[:2] for x in tools],[x[:2] for x in other]),
              first_tool_receipt=first_difference([x[-1] for x in tools],[x[-1] for x in other]))
    need(diff["first_prompt"]!=1,"Different initial prompt")
    return diff


def trajectory(where,rec,calls,trace,cost):
    steps=trace["steps"]
    adv=n.read(where/"advice.json") if (where/"advice.json").exists() else []
    obs={o["step"]:o for o in n.read(where/"observations.json")} if adv else {}
    automatic=[]
    for row in adv:
        entry=(row.get("read") or {}).get("receipt")
        if not entry:
            continue
        args=entry["args"]
        ref=entry["step"]
        need(ref<0 and obs[ref]["arguments"]==args and obs[ref]["tool"]==entry["tool"],"Different observation")
        node=args.get("resource_type") in ("node","nodes")
        item=dict(after=row["source_step"],resource=args.get("resource_type"),status=entry["status"])
        if node:
            event=node_history(obs[ref]["observation"],args["name"])
            item["transition"]=event["status"]
        if row.get("packet"):
            packet=row["packet"]
            need(node and packet["node_transition"]==event and ref in packet["source_steps"]
                 and packet["node_observed"]==args["name"] and
                 render(packet) in steps[row["source_step"]]["prompt"],"Unmatched packet")
            item["displayed_at"]=row["source_step"]+1
        automatic.append(item)
    previews=[]
    for step in steps:
        args=step.get("action_input") or {}
        item=dict(step=step["step_id"],kind=step["action_type"],action=step.get("action_name"),
                  error=bool(step.get("error")),notice=MARKER in step["prompt"],
                  event_in_input="NodeNotSchedulable" in step["prompt"],
                  event_in_response="NodeNotSchedulable" in (step.get("raw_model_output") or ""))
        if step["action_type"]=="tool":
            item.update(resource=args.get("resource_type"),wide=args.get("output_wide"))
        previews.append(item)
    use=rec["model_accounting"]
    return dict(status=rec["status"],stop=trace["stop_reason"],steps=previews,auto=automatic,
                tools=rec["tools"],reads=rec["automatic_reads"],calls=len(calls),
                seconds=round(n.read(where/"execution.json")["elapsed_seconds"],2),
                prompt=use["input_tokens"],output=use["output_tokens"],tokens=use["total_tokens"],debit=cost)


def main(root):
    repo=Path(os.environ["GITHUB_WORKSPACE"])/"report"
    out=unpack(Path(os.environ["RUNNER_TEMP"])/"native79.tar.gz",root)
    study,seq,data,account=check_run(out,repo/paths(SELECT),os.environ["PLAN79"],os.environ["RUN79"])
    rows={}
    for case,arm in seq:
        if (case,arm) not in data:
            continue
        row=trajectory(*data[case,arm])
        rows[case,arm]=row
    print("ACCOUNT79",json.dumps(account))
    pairs={}
    for case in [x["case"] for x in study["assignments"]]:
        if all((case,a) in data for a in study["arms"]):
            pairs[case]=compare(*[data[case,a][3]["steps"] for a in study["arms"]])
    shutil.copyfile(out/"frozen-native-plan.json",out/"plan.json")
    with redirect_stdout(StringIO()):
        scores=n.score(n.ROOT,out)
    from evaluation import extract_final_answer_payload, load_ground_truth, prediction_scores
    from runtime.contracts import root_cause_list_str
    allowed=set(re.findall(r"(?m)^- ([a-z_0-9]+) ",root_cause_list_str))
    need(len(scores["per_case_metrics"])==len(rows),"Official results missing")
    for line in scores["per_case_metrics"]:
        case,arm=line["case"],line["arm"]
        _,cat,name=case.split("/")
        row=rows[case,arm]
        row["metrics"]=line["metrics"]
        gt=load_ground_truth(n.ROOT/"process-label/boutique"/cat,name)
        payload,_=extract_final_answer_payload(data[case,arm][3])
        preds=(payload or {}).get("top_3_predictions",[])
        row["ranks"]=[dict(cause=p["root_cause"] if p["root_cause"] in allowed else "other",
                           **prediction_scores([p],gt)) for p in preds]
        print("ROW79",case,arm,json.dumps(row,separators=(",",":")))
    for case,pair in pairs.items():
        print("PAIR79",case,json.dumps(pair))
    print("OFFICIAL79",json.dumps(scores["metrics_on_common_cases"]))
    for (case,arm),(_,_,_,trace,_) in data.items():
        print("REPLAY79",case,arm,json.dumps(replay(case,arm,study,trace["steps"])))


if __name__=="__main__":
    with TemporaryDirectory() as d:
        main(Path(d))
