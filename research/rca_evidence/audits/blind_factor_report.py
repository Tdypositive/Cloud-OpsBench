"""Post-response paired evaluation. Never import labels while preparing requests."""
from collections import Counter, defaultdict
import json
import re
from statistics import mean
import sys

from blind_factors import EDGES, NAMES
from blind_node_review import INSTRUCTION, digest, dump
from blind_review_scoring import bind
from reconcile_blind import base

VALID = {"right", "wrong", "abstain"}


def citation(prompt, text):
    """Distinguish source references from actual event lines. No semantic inference."""
    event = json.loads(prompt[len(INSTRUCTION):])["observations"][-1]
    refs = set(json.loads(text)["evidence_ids"])
    selected = [s["text"] for s in event["spans"] if s["id"] in refs]
    if not selected:
        return "uncited"
    if len(event["spans"]) == 1:
        return "empty_section" if re.fullmatch(r"Events:\s*<none>\s*", selected[0]) else "whole_section"
    return ("event_row" if any(re.match(r"\s*(Normal|Warning)\s+\S+\s+\S+", s)
                               for s in selected) else "non_event_line")


def evaluate(rows, prior, fresh, judge):
    # Validate the complete union, including cross-run response-id uniqueness.
    bound, _ = bind(rows, prior+fresh)
    _, costs = bind(rows, fresh)
    receipts = {r["prompt_sha256"]:r for r in prior+fresh}
    reused = {r["prompt_sha256"] for r in prior}
    arms = {name:Counter() for name in NAMES}
    transitions = defaultdict(Counter)
    paired = defaultdict(lambda:defaultdict(list))
    complete = 0
    for row in rows:
        case = tuple(row["case"])
        outcomes = []
        keys = [digest(p) for p in row["prompts"]]
        for i,(arm,key,prompt) in enumerate(zip(NAMES,keys,row["prompts"],strict=True)):
            status, choice, _ = bound.get(key, ("missing", None, False))
            if status == "selected":
                status = "right" if judge(case,choice) else "wrong"
                if i:
                    arms[arm][citation(prompt,receipts[key]["text"])] += 1
            arms[arm][status] += 1
            outcomes.append(status)
        complete += all(v in VALID for v in outcomes)
        for i,j in EDGES:
            name = NAMES[i]+"_to_"+NAMES[j]
            a,b = outcomes[i],outcomes[j]
            sources = ["all", "fresh" if not reused.intersection([keys[i],keys[j]]) else "with_history",
                       "stratum_"+row["status"]]
            for source in sources:
                group = name+"/"+source
                t = transitions[group]
                t["positions"] += 1
                if keys[i] == keys[j]:
                    t["unchanged_input"] += 1
                elif a not in VALID or b not in VALID:
                    t["incomplete"] += 1
                else:
                    t["matched"] += 1
                    t[a+"_to_"+b] += 1
                    paired[group][case].append(int(b=="right") - int(a=="right"))
    for group, counts in transitions.items():
        cases = paired[group]
        counts["cases"] = len(cases)
        counts["case_delta"] = mean(mean(d) for d in cases.values()) if cases else None
    return dict(complete=complete, arms=arms, contrasts=dict(transitions),
                new_receipts=len(fresh), new_provider_tokens=costs["provider_tokens"],
                new_settled=costs["charged"])


def report(rows, prior, bank, fresh):
    if (len(fresh) > len(bank) or [r["prompt_sha256"] for r in fresh] !=
            [k for k,_ in bank[:len(fresh)]]):
        raise ValueError("Dispatch order disagrees with frozen plan")
    sys.path.insert(0, str(base.gap.REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    def judge(case, candidate):
        gt = load_ground_truth(base.gap.REPO/"process-label/boutique"/case[0],case[1])
        if not gt.get("fault_object") or not gt.get("root_cause"):
            raise ValueError("Incomplete ground truth")
        return bool(prediction_scores([candidate],gt)["JRA"])
    result = evaluate(rows,prior,fresh,judge)
    for key,value in result.items():
        if key == "contrasts":
            for group, counts in sorted(value.items()):
                print("REPORT",group,dump(counts))
        else:
            print("REPORT",key,dump(value))
    return result
