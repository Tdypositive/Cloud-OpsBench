"""One-step offline attribution. Read only the registered run's encrypted reply artifact."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import tarfile
from types import SimpleNamespace as NS
from unittest.mock import patch

from state_panel100 import (inputs, fingerprint, COUNT, LIMIT, FROZEN, REPO,
                            order, SELECT, need, engine, digest)
import blind_event_score
from branch_ledger import paths, fold
from overnight_budget import billed_tokens
from replay98 import registry, PlacementLedger, canonical, bound, tag
from diagnostic_isolation_probe import metadata_canary
from runtime.core import OutputParser, ToolExecutor
from runtime.skills import SymptomDagRegistry


def materialize(panel, replies, rt):
    """No prediction scores or labels here. Limit each received decision to one local tool."""
    parser = OutputParser()
    skills = SymptomDagRegistry.load(REPO/"agents/cloudops_skill_agent/harness/skills/boutique",
                                     expected_system="boutique")
    rules = rt.component.load_rules()
    records = []
    for j, (rep,i,arm) in enumerate(order(panel)):
        r = panel[i]
        cell = dict(index=j, rep=rep+1, trace=r["trace"], kind=r["kind"], arm=arm,
                    status="missing", goals=(r["advice"] or {}).get("goals",[]), offered=bool((r["advice"] or {}).get("check")))
        records.append(cell)
        if j >= len(replies):
            continue
        reply = replies[j]
        need(reply["prompt_sha256"] == r[arm],"Wrong decision input")
        usage = reply["usage"]
        cell.update(status="invalid", tokens=usage["total_tokens"], prompt=usage["prompt_tokens"],
                    output=usage["completion_tokens"], reasoning=usage["completion_tokens_details"]["reasoning_tokens"],
                    charged=billed_tokens(usage), finish=reply["finish_reason"])
        parsed = parser.parse(reply.get("text") or "")
        if parsed.get("type") != "tool":
            continue
        name,args = parsed["action_name"],parsed["action_input"]
        if name == "Submit":
            if not parser.validate_submit_payload(args):
                first = args["top_3_predictions"][0]
                cell.update(status="submit",first=first,choice=(name,first["fault_object"],first["root_cause"]))
            continue
        if name == "SelectSymptom":
            symptom=args.get("symptom_id")
            if isinstance(symptom,str) and symptom in skills.dags:
                cell.update(status="symptom",choice=(name,symptom))
            continue
        case = r["case"]
        with metadata_canary(REPO/"benchmark"/"boutique"/case[0]/case[1]) as guard:
            reg=registry(case)
            ns=r["namespace"]
            action=canonical(name,args,reg,ns)
            if not action:
                continue
            prefix=[step for step in r["prefix"] if step["action_type"]=="tool"]
            prior=[canonical(s["action_name"],s["action_input"],reg,ns) for s in prefix]
            check=(r["advice"] or {}).get("check")
            expected=canonical(check["tool"],check["arguments"],reg,ns) if check else None
            ledger=PlacementLedger(ns,rt.component,rules)
            for step in prefix:
                ledger.append(NS(**step))
            before=bound(ledger)
            response=ToolExecutor(reg).execute(name,args)
            step=dict(step_id=r["request"],action_type="tool",action_name=name,action_input=args,
                      observation=response["observation"],error=response["error"])
            ledger.append(NS(**step))
            cell.update(status="tool", tool=tag(action), choice=action, receipt=ledger.entries[-1]["status"],
                        repeated=action in prior, matches=action==expected, step=step,
                        new_bm=sorted(set(bound(ledger))-set(before)),
                        change=ledger.state["P"]["kind"])
        need(guard["label_read_attempts"]==0,"Label read during observation")
    return records


def evaluate(panel, records):
    from evaluation import prediction_scores, load_ground_truth, load_process_annotation, agent_trajectory, evaluate_trajectory
    source={r["trace"]:r for r in panel}
    labels={}
    for cell in records:
        row=source[cell["trace"]]
        case=tuple(row["case"])
        if case not in labels:
            root=REPO/"process-label"/"boutique"/case[0]
            labels[case]=(load_ground_truth(root,case[1]),load_process_annotation(root,case[1]))
        truth,ann=labels[case]
        if cell["status"]=="submit":
            scores=prediction_scores([cell.pop("first")],truth)
            cell.update(status="right" if scores["JRA"] else "wrong",
                        obj=bool(scores["CA"]),mechanism=bool(scores["FA"]))
        if cell["status"]=="tool":
            seq=[s for s in row["prefix"] if s["action_type"]=="tool"]
            step=cell.pop("step")
            def milestones(steps):
                e=evaluate_trajectory(ann,agent_trajectory(dict(steps=steps)))
                return set(e.established_ids)-set(e.manual_review_milestones)
            cell["added"]=len(milestones(seq+[step])-milestones(seq)) if not step["error"] else 0
            cell["new_joint"]=any(bool(prediction_scores([dict(root_cause=v.split("@",1)[0],
                        fault_object=v.split("@",1)[1])],truth)["JRA"])
                        for v in cell.pop("new_bm") if "@" in v)
    return records


def redact(records):
    """Encode choice equivalence only within each prefix; no generated arguments or answer text."""
    choices={}
    for row in records:
        value=row.pop("choice",None)
        if value is not None:
            group=choices.setdefault(row["trace"],{})
            row["decision"]=group.setdefault(tuple(value),len(group)+1)
    return records


def read_artifact(run,pid,bank,payloads):
    home=Path(paths(SELECT))
    def read(key):
        return json.loads((home/(key+".json")).read_bytes())
    act,cut,doc=map(read,("activation","opening","journal"))
    fold(doc,cut,SELECT,act["opening_sha256"])
    a,p=read("approvals/"+pid),read("plans/"+pid)
    need(a["plan"]==pid and a["study_id"]==p["study_id"]==FROZEN==fingerprint(payloads)
         and p["phase"]=="100.2" and a["batch_cap"]==LIMIT and a["calls"]==COUNT
         and a["plan_document_sha256"]==digest(p)
         and act["authorized_plans"][pid]["approval_sha256"]==digest(a),"Registration mismatch")
    with tarfile.open(Path(os.environ["RUNNER_TEMP"])/"event100.tar.gz","r:gz") as ar:
        files=[m for m in ar.getmembers() if m.name=="v2-run/replies.jsonl"]
        need(len(files)==1 and files[0].isfile() and files[0].size<100_000_000,"Reply stream unavailable")
        raw=[json.loads(line) for line in ar.extractfile(files[0])]
    with patch.object(blind_event_score,"LIMIT",LIMIT):
        return blind_event_score.reconcile(doc,a,run,bank,payloads,raw,expected=COUNT)


def cases():
    panel,bank,payloads=inputs()
    # Bind the per-run namespace through the same historical source used by the replay.
    from state_panel100 import stage,fixture,TemporaryDirectory
    with TemporaryDirectory() as d:
        _,records=stage(Path(d))
        for row in panel:
            r=records[row["trace"]-1]
            need(r[1]==row["case"],"Case mismatch")
            row["namespace"]=fixture.read(r[0])["metadata"]["namespace"]
    return panel,bank,payloads


def main():
    with redirect_stdout(StringIO()):
        panel,bank,payloads=cases()
        replies,account=read_artifact(os.environ["EVENT_RUN"],os.environ["EVENT_PLAN"],bank,payloads)
        with engine(REPO) as rt:
            records=materialize(panel,replies,rt)
        frozen=digest(records)
        rows=redact(evaluate(panel,records))
    need(len(rows)==COUNT,"Missing planned rows")
    if account["settled"]==account["saved"]:
        need(sum(r.get("charged",0) for r in rows)==account["settled_tokens"],"Debit mismatch")
    print("ACCOUNT100",json.dumps(dict(account=account,frozen=frozen),sort_keys=True))
    for row in rows:
        print("ROW100",json.dumps(row,sort_keys=True,separators=(",",":")))


if __name__=="__main__":
    main()
