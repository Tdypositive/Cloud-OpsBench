"""Recover frozen inputs and verify the paid prefix. Never send a preceding item again."""
from collections import Counter
from pathlib import Path
import json
import os
import sys
import tarfile

import blind_review_batch as base
from blind_node_review import digest, dump, ARMS
from blind_review_scoring import bind, summarize

ORIGIN = "50862765197"
PREFIX = "51c6946cc062ab4fb53d0a58695ff6e12b1e13dd"
FIRST = 8
USED = 129309
HELD = 1385024
BATCH = 3000000


def extract(archive, directory):
    with tarfile.open(archive, "r:gz") as tf:
        for name in ("views.json","replies.jsonl"):
            entry = tf.getmember("blind/"+name)
            if not entry.isfile() or entry.size > 5000000:
                raise ValueError("Unexpected archive content")
            content = tf.extractfile(entry).read()
            with (directory/name).open("xb") as f:
                f.write(content)


def check(directory):
    samples = json.loads((directory/"views.json").read_bytes())
    bank = base.verified(samples)
    replies = [json.loads(s) for s in (directory/"replies.jsonl").read_bytes().splitlines()]
    if [r["prompt_sha256"] for r in replies] != [k for k,_ in bank[:len(replies)]]:
        raise ValueError("Non-prefix journal")
    _, usage = bind(samples,replies[:FIRST])
    if (usage["charged"]!=USED or usage["received"]!=7 or usage["failures"]!=1
            or replies[FIRST-1].get("error")!="APITimeoutError"):
        raise ValueError("Historical prefix not verified")
    return samples,bank,replies


def reconcile(doc, sha, bank, replies):
    prior = doc["batches"][-1]
    charges = [r["charge"] for b in doc["batches"] for r in b["rows"]]
    if (sha!=PREFIX or doc["limit"]!=base.GLOBAL or sum(charges)!=base.PRIOR+USED+HELD
            or prior["identity"]["run"]!=ORIGIN or prior["identity"]["plan"]!=base.PLAN
            or len(replies)!=FIRST or len(prior["arms"])!=FIRST or len(prior["rows"])!=FIRST):
        raise ValueError("Paid prefix has changed")
    for i, (receipt, item, row) in enumerate(zip(replies,prior["arms"],prior["rows"],strict=True)):
        paid = i < FIRST-1
        expected = base.budget.billed_tokens(receipt["usage"]) if paid else HELD
        if (item["pair"]!=[bank[i][0],"blind_snapshot_comparison"]
                or item["state"]!=("complete" if paid else "active")
                or row!=dict(arm=i,charge=expected,settled=paid)):
            raise ValueError("Mismatched receipt")


def report(directory):
    samples, bank, replies = check(directory)
    sys.path.insert(0,str(base.gap.REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    def judge(case,p):
        gt = load_ground_truth(base.gap.REPO/"process-label/boutique"/case[0],case[1])
        assert gt.get("fault_object") and gt.get("root_cause")
        return bool(prediction_scores([p],gt)["JRA"])
    bound, usage = bind(samples,replies)
    print("PAIRED accounting",dump(usage))
    output = {}
    for name, rows in (("all",samples),("no_pair",[s for s in samples if s["status"]=="no_pair"]),
                       ("transition",[s for s in samples if s["status"]=="toward_disabled"])):
        keys = {digest(p) for s in rows for p in s["prompts"]}
        spent = [r for r in replies if r["prompt_sha256"] in keys]
        summary = summarize(rows,spent,judge)
        complete, matrix = Counter(), Counter()
        for s in rows:
            case = tuple(s["case"])
            outcome = []
            for arm,prompt in zip(ARMS,s["prompts"],strict=True):
                status,choice,cited = bound.get(digest(prompt),("missing",None,False))
                if status=="selected":
                    outcome.append("R" if judge(case,choice) else "W")
                    if arm=="events":
                        complete["history_cited_correct" if outcome[-1]=="R" else "history_cited_wrong"]+=int(cited)
                else:
                    outcome.append(dict(missing="M",failure="F",abstain="A",invalid="I")[status])
            matrix["".join(outcome)] += 1
            if set(outcome)<=set("RWA"):
                complete["n"]+=1
                for i,arm in enumerate(ARMS):
                    complete[arm]+=outcome[i]=="R"
        print("PAIRED",name,dump(matrix),dump(complete))
        if name=="all":
            for k,v in sorted(summary["results"].items()):
                print("PAIRED",k,dump(v))
        output[name]=dict(summary=summary,complete=complete,matrix=matrix)
    (directory/"partial_analysis.json").write_text(dump(output))

if __name__=="__main__":
    tmp = Path(os.environ["RUNNER_TEMP"])
    directory = tmp/"blind"
    command, = sys.argv[1:]
    if command=="recover":
        directory.mkdir(mode=0o700)
        extract(tmp/"saved.tar.gz", directory)
        samples,bank,replies = check(directory)
        assert len(replies) == FIRST
        print("PAIRED verified prior responses",FIRST-1,"unconfirmed",1,"unsent",len(bank)-FIRST)
        report(directory)
    elif command=="report":
        report(directory)
    else:
        raise ValueError("Unexpected mode")
