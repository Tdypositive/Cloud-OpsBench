"""Offline readback on the encrypted prefix only. Emit aggregates, no raw answers."""
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import sys

from reconcile_blind import extract, check, report, base
from blind_review_scoring import bind
from blind_node_review import ARMS, INSTRUCTION, digest, dump, identity


def main():
    tmp = Path(os.environ["RUNNER_TEMP"])
    directory = tmp/"analysis"
    directory.mkdir(mode=0o700)
    extract(tmp/"saved.tar.gz",directory)
    samples, bank, replies = check(directory)
    bound, usage = bind(samples, replies)
    assert len(replies)==15 and usage["received"]==14 and usage["charged"]==236896
    assert usage["provider_tokens"]==140048
    report(directory)
    sys.path.insert(0,str(base.gap.REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    answers = {r["prompt_sha256"]:r for r in replies}
    totals = defaultdict(Counter)
    cases = set()
    for sample in samples:
        family, index = sample["case"]
        label = load_ground_truth(base.gap.REPO/"process-label/boutique"/family, index)
        keys = [digest(p) for p in sample["prompts"]]
        picks = {}
        for arm,key in zip(ARMS,keys,strict=True):
            status,chosen,cited = bound.get(key,("missing",None,False))
            if status!="selected":
                continue
            picks[arm]=identity(chosen)
            cases.add((family,index))
            metrics=prediction_scores([chosen],label)
            counts = totals[arm]
            counts["selected"] += 1
            counts["correct_object"] += int(metrics["CA"])
            counts["correct_mechanism"] += int(metrics["FA"])
            counts["correct_pair"] += int(metrics["JRA"])
            counts["kept_first"] += identity(chosen)==identity(sample["lead"])
            counts["same_target"] += identity(chosen)==identity(sample["target"])
            counts["chose_new"] += keys[0]!=keys[1] and identity(chosen)==identity(sample["target"])
            counts["history_ref"] += cited
            body = json.loads(sample["prompts"][ARMS.index(arm)][len(INSTRUCTION):])
            refs = json.loads(answers[key]["text"])["evidence_ids"]
            sources = {o["tool"] for o in body["observations"] for s in o["spans"] if s["id"] in refs}
            for tool in sources:
                counts["cited_"+tool] += 1
            if arm=="events" and metrics["JRA"]:
                totals["event_hit"].update(sources)
                totals["event_hit"]["chose_new"]+=keys[0]!=keys[1] and identity(chosen)==identity(sample["target"])
        for i,j in ((0,1),(1,2),(0,2)):
            a,b=ARMS[i],ARMS[j]
            if a not in picks or b not in picks:
                continue
            group=totals[a+"_"+b]
            group["paired"]+=1
            group["different_prompt"]+=keys[i]!=keys[j]
            group["changed_choice"]+=picks[a]!=picks[b]
    print("READBACK represented_cases",len(cases))
    for name,count in sorted(totals.items()):
        print("READBACK",name,dump(count))
    # Planning diagnostic, not reordering the executed batch. No response or label inputs.
    bundles = sorted(({digest(p) for p in s["prompts"]} for s in samples),
                     key=lambda keys:digest(dump(sorted(keys))))
    alternative = list(dict.fromkeys(k for bundle in bundles for k in sorted(bundle)))
    assert set(alternative)=={k for k,_ in bank}
    for order in ([k for k,_ in bank],alternative):
        prefix = set(order[:len(replies)])
        print("READBACK planned_complete_at_15",sum(g<=prefix for g in bundles))


if __name__=="__main__":
    main()
