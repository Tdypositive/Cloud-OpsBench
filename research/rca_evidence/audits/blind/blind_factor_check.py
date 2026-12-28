"""Verify the encrypted response bundle against the live ledger and analyze case sensitivity."""
import base64
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
from statistics import mean
import tarfile
from tempfile import TemporaryDirectory

from blind_factor_batch import COUNT, PLAN, RESERVE, restore_plan
from blind_factor_report import report, citation
from blind_factors import EDGES, NAMES
from blind_node_review import digest, dump
from blind_review_scoring import bind
from reconcile_blind import base, extract


def verify(doc, run, bank, replies):
    found = [b for b in doc["batches"] if b["identity"]["plan"]==PLAN]
    if len(found)!=1 or found[0]["identity"]["run"]!=run:
        raise ValueError("Unexpected batch")
    batch, = found
    if len(batch["rows"]) != len(replies) or len(replies)>COUNT:
        raise ValueError("Missing receipts")
    for i,(receipt, row, arm) in enumerate(zip(replies,batch["rows"],batch["arms"],strict=True)):
        paid = receipt["status"]=="received"
        charge = base.budget.billed_tokens(receipt.get("usage")) if paid else RESERVE
        if (row!=dict(arm=i,charge=charge,settled=paid)
                or receipt["prompt_sha256"]!=bank[i][0]
                or arm!=dict(pair=[bank[i][0],"blind_snapshot_comparison"],state="complete" if paid else "active")):
            raise ValueError("Receipt and ledger disagree")
    return sum(r["charge"] for r in batch["rows"])


def sensitivity(groups):
    values = [mean(v) for v in groups.values()]
    leave = [mean(values[:i]+values[i+1:]) for i in range(len(values))] if len(values)>1 else []
    return dict(cases=len(values), better=sum(v>0 for v in values), worse=sum(v<0 for v in values),
                tied=sum(v==0 for v in values), within_case_reversal=sum(min(v)<0<max(v) for v in groups.values()),
                delta=mean(values) if values else None, leave_min=min(leave,default=None),leave_max=max(leave,default=None))


def diagnose(rows, samples, prior, fresh, judge):
    answers,_ = bind(rows, prior+fresh)
    receipts = {r["prompt_sha256"]:r for r in prior+fresh}
    groups = defaultdict(lambda:defaultdict(list))
    leads = defaultdict(Counter)
    citations = defaultdict(Counter)
    selected = defaultdict(Counter)
    shifts = defaultdict(Counter)
    line_pairs = Counter()
    source_usage = defaultdict(list)
    fresh_keys = {r["prompt_sha256"] for r in fresh}
    ages = []
    for row, source in zip(rows,samples,strict=True):
        case = tuple(row["case"])
        lead = judge(case,source["lead"])
        scores = []
        for name,prompt in zip(NAMES,row["prompts"],strict=True):
            key = digest(prompt)
            status, pick, _ = answers.get(key,("missing",None,None))
            if status not in ("selected","abstain"):
                scores.append(None)
                continue
            right = int(status=="selected" and judge(case,pick))
            scores.append(right)
            category = "abstain" if status=="abstain" else "correct" if right else "wrong"
            leads[name][("correct_draft_" if lead else "wrong_draft_")+category]+=1
            if status=="selected":
                selected[name]["same_as_draft" if (pick["root_cause"],pick["fault_object"])==
                                (source["lead"]["root_cause"],source["lead"]["fault_object"]) else "other"]+=1
                if name!="expanded":
                    kind = citation(prompt,receipts[key]["text"])
                    citations[name][kind+"_"+category]+=1
            if key in fresh_keys and (name!="lines" or prompt!=row["prompts"][1]):
                rec = receipts[key]
                source_usage[name].append(rec["usage"]["total_tokens"])
                ages.append(rec["elapsed"])
        for a,b in (*EDGES, (0,3)):
            if scores[a] is None or scores[b] is None or row["prompts"][a]==row["prompts"][b]:
                continue
            edge = NAMES[a]+"_to_"+NAMES[b]
            delta = scores[b]-scores[a]
            groups[edge][case].append(delta)
            label = "gain" if delta>0 else "loss" if delta<0 else "same"
            shifts[edge][("right_draft_" if lead else "wrong_draft_")+label]+=1
            if a==0 and b==3 and {digest(row["prompts"][i]) for i in (a,b)}<=fresh_keys:
                groups["expanded_to_lines_new_only"][case].append(delta)
            if a==1 and b==3:
                prompt = row["prompts"][b]
                pick = answers[digest(prompt)][0]
                kind = citation(prompt,receipts[digest(prompt)]["text"]) if pick=="selected" else pick
                line_pairs[kind+"_"+label]+=1
    print("CHECK lines",dump(line_pairs))
    print("CHECK shifts",dump(shifts))
    print("CHECK usage",dump({k:[len(v),sum(v)] for k,v in source_usage.items()}),
          "over180",sum(t>180 for t in ages))
    for name, cases in groups.items():
        print("CHECK sensitivity", name, dump(sensitivity(cases)))
    for name in NAMES:
        print("CHECK draft",name,dump(leads[name]),dump(selected[name]),dump(citations[name]))


def main():
    saved = Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz"
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        extract(saved,folder)
        samples = json.loads((folder/"views.json").read_bytes())
        rows, bank, prior = restore_plan(folder)
        from blind_event_preview import preview
        print("PREVIEW59", dump(preview(rows)))
        fresh = []
        with tarfile.open(saved,"r:gz") as tf:
            for i in range(COUNT):
                path = f"blind/answer-{i:03}.json"
                if path not in tf.getnames():
                    continue
                entry = tf.getmember(path)
                if i!=len(fresh) or not entry.isfile() or entry.size>5000000 or tf.getnames().count(path)!=1:
                    raise ValueError("Missing or invalid reply")
                fresh.append(json.loads(tf.extractfile(entry).read()))
            original = json.loads(tf.extractfile("blind/factor-results.json").read())
    import httpx
    with httpx.Client(timeout=30,headers={"Authorization":"Bearer "+os.environ.pop("READ_TOKEN")}) as client:
        r = client.get(base.URL,params={"ref":base.BRANCH})
        r.raise_for_status()
        doc = json.loads(base64.b64decode(r.json()["content"]))
    total = verify(doc,os.environ["SOURCE_RUN"],bank,fresh)
    if report(rows,prior,bank,fresh) != original:
        raise ValueError("Replay changed aggregate measures")
    print("CHECK verified",len(fresh),"debit",total)
    from evaluation import load_ground_truth, prediction_scores
    def judge(case,p):
        gt = load_ground_truth(base.gap.REPO/"process-label/boutique"/case[0],case[1])
        return bool(prediction_scores([p],gt)["JRA"])
    diagnose(rows,samples,prior,fresh,judge)
    from blind_event_attribution import audit
    result = audit(rows, samples, prior, fresh, judge)
    print("EVENT58 flow", dump(result["flow"]))
    for key, summary in result["groups"].items():
        print("EVENT58", key, dump(summary))


if __name__ == "__main__":
    main()
