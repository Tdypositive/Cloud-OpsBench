"""Aggregate paired reviews only after request IDs and response receipts are checked."""
from collections import Counter, defaultdict
from statistics import mean
import json

from blind_node_review import ARMS, INSTRUCTION, digest, parse, requests
from overnight_budget import billed_tokens, MODEL


def bind(samples, replies):
    prompts = dict(requests(samples))
    events = {digest(row["prompts"][-1]) for row in samples}
    bound, seen = {}, set()
    usage = Counter(planned=len(prompts))
    for reply in replies:
        key = reply["prompt_sha256"]
        if key not in prompts or key in bound or reply["model"] != MODEL:
            raise ValueError("unplanned, duplicated or wrong model response")
        if reply["status"] != "received":
            bound[key] = ("failure", None, False)
            usage["failures"] += 1
            continue
        ident = reply.get("response_id")
        charge = billed_tokens(reply.get("usage"))
        if not ident or ident in seen or not charge:
            raise ValueError("missing or duplicated response ID or invalid usage")
        seen.add(ident)
        usage["received"] += 1
        usage["charged"] += charge
        usage["provider_tokens"] += reply["usage"]["total_tokens"]
        prompt = prompts[key]
        verdict, candidate = (parse(prompt, reply.get("text")) if reply.get("finish_reason")=="stop"
                              else ("invalid",None))
        cited = False
        if verdict == "selected" and key in events:
            body = json.loads(prompt[len(INSTRUCTION):])
            spans = body["observations"][-1]["spans"]
            snippets = {s["id"] for s in spans} if spans and spans[0]["text"].startswith("Events:") else set()
            cited = bool(snippets.intersection(json.loads(reply["text"])["evidence_ids"]))
        bound[key] = (verdict, candidate, cited)
    usage["missing"] = len(prompts)-len(bound)
    return bound, usage


def summarize(samples, replies, judge):
    bound, usage = bind(samples,replies)
    totals = defaultdict(Counter)
    paired = defaultdict(lambda:defaultdict(list))
    matched = defaultdict(lambda:defaultdict(list))
    comparable = {"right", "wrong", "abstain"}
    for row in samples:
        case = tuple(row["case"])
        original = "right" if judge(case,row["lead"]) else "wrong"
        results = {}
        for arm,prompt in zip(ARMS,row["prompts"],strict=True):
            verdict, chosen, cited = bound.get(digest(prompt), ("missing",None,False))
            value = ("right" if judge(case,chosen) else "wrong") if verdict=="selected" else verdict
            results[arm] = value
            totals[arm]["slots"] += 1
            totals[arm][original+"_to_"+value] += 1
            totals[arm]["correct"] += value=="right"
            totals[arm]["cited_history"] += arm=="events" and cited
        for first,last in zip(ARMS,ARMS[1:]):
            pair = first+"_to_"+last
            a,b = results[first],results[last]
            totals[pair][a+"_to_"+b] += 1
            if row["prompts"][ARMS.index(first)] != row["prompts"][ARMS.index(last)]:
                totals[pair]["changed_inputs"] += 1
                totals[pair]["changed_gain"] += a=="wrong" and b=="right"
                totals[pair]["changed_harm"] += a=="right" and b=="wrong"
            delta = int(b=="right")-int(a=="right")
            paired[pair][case].append(delta)
            if a in comparable and b in comparable:
                totals[pair]["matched"] += 1
                if row["prompts"][ARMS.index(first)] != row["prompts"][ARMS.index(last)]:
                    matched[pair][case].append(delta)
                    totals[pair]["matched_changed"] += 1
                    totals[pair]["matched_gain"] += delta == 1
                    totals[pair]["matched_harm"] += delta == -1
                    totals[pair]["matched_abstentions"] += "abstain" in (a, b)
            else:
                totals[pair]["unpaired"] += 1
    for pair, by_case in paired.items():
        totals[pair]["distinct_cases"] = len(by_case)
        # Keep the registered all-slot score separate from paired evidence.
        totals[pair]["all_slot_case_delta"] = mean(mean(v) for v in by_case.values())
        totals[pair]["mean_case_delta"] = (totals[pair]["all_slot_case_delta"]
                                             if not totals[pair]["unpaired"] else None)
        cases = matched[pair]
        totals[pair]["matched_cases"] = len(cases)
        totals[pair]["matched_case_delta"] = mean(mean(v) for v in cases.values()) if cases else None
        for field in ("matched", "matched_changed", "unpaired", "matched_gain", "matched_harm",
                      "matched_abstentions", "changed_inputs"):
            totals[pair].setdefault(field, 0)
    return dict(usage=usage,results=dict(totals))
