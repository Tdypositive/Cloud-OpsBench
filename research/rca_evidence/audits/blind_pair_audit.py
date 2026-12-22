"""Read-only analysis of an interrupted, pre-registered three-view experiment."""
from collections import Counter
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from blind_design import preview
from blind_contrast import contrast_pair
from blind_node_review import ARMS, INSTRUCTION, digest, dump
from blind_review_scoring import bind, summarize
from reconcile_blind import base, check, extract

# Settled charges from runs 50862765197 and 50866084740 in request order.
# The eighth request is unresolved. Its reservation remains in the ledger.
EXPECTED = (21137, 17528, 16228, 28278, 27619, 6124, 12395, None, 20060, 23610, 8318, 15983, 12825, 11494, 15297)


def verify_prefix(replies):
    charges = tuple(base.budget.billed_tokens(r["usage"]) if r["status"] == "received"
                    else None for r in replies)
    if charges != EXPECTED:
        raise ValueError("Unexpected continuation receipts")


def prepare_comparisons(samples):
    # Freeze without looking at model outcomes or consulting the scorer.
    cards, keys = [], []
    with base.gap.engine(base.gap.REPO) as rt:
        rules = rt.component.load_rules()
        for row in samples:
            _, b, c = row["prompts"]
            x, y, card = contrast_pair(b, c, rt.component, rules)
            keys.append([digest(x), digest(y)])
            cards.append(card)
    print("AUDIT comparison_plan", dump(dict(plan=digest(dump(keys)), available=sum(map(bool,cards)))))
    return cards


def analyze(samples, replies, judge, cards):
    answers, usage = bind(samples, replies)
    texts = {r["prompt_sha256"]: r.get("text") for r in replies}
    print("AUDIT usage", dump(usage))
    results = summarize(samples, replies, judge)["results"]
    for pair in ("original_to_expanded", "expanded_to_events"):
        print("AUDIT", pair, dump(results[pair]))
    complete = observed = 0
    counts = {arm: Counter() for arm in ARMS}
    cited_tools, reasons, lengths = Counter(), Counter(), Counter()
    for sample, card in zip(samples, cards, strict=True):
        case = tuple(sample["case"])
        lead = sample["lead"]
        comparable = 0
        for arm, prompt in zip(ARMS, sample["prompts"], strict=True):
            key = digest(prompt)
            status, choice, cited = answers.get(key, ("missing", None, False))
            c = counts[arm]
            c[status] += 1
            if status not in ("selected", "abstain"):
                continue
            comparable += 1
            body = json.loads(prompt[len(INSTRUCTION):])
            covered = any(judge(case, p) for p in body["candidates"])
            c["covered"] += covered
            c["correct_lead"] += judge(case, lead)
            if status == "abstain":
                continue
            right = judge(case, choice)
            c["selected_correct"] += right
            c["wrong_despite_coverage"] += covered and not right
            c["unavailable"] += not covered
            c["lead_harmed"] += judge(case, lead) and not right
            c["lead_rescued"] += not judge(case, lead) and right
            c["changed_object"] += choice["fault_object"] != lead["fault_object"]
            c["changed_mechanism"] += choice["root_cause"] != lead["root_cause"]
            c["first_displayed"] += body["candidates"][0] == choice
            c["history_cited"] += cited
            if arm != "original":
                old = json.loads(sample["prompts"][0][len(INSTRUCTION):])["candidates"]
                c["opportunity"] += len(old) < len(body["candidates"])
                c["chose_added"] += choice not in old
            refs = set(json.loads(texts[key])["evidence_ids"])
            for obs in body["observations"]:
                if any(span["id"] in refs for span in obs["spans"]):
                    cited_tools[obs["tool"]] += 1
            if card and any(choice["id"] in group for group in card["joint_covers"]):
                c["joint_only_right" if right else "joint_only_wrong"] += 1
                options = {p["id"]:p for p in body["candidates"]}
                c["joint_with_listed_correct_rival"] += not right and any(
                    choice["id"] in group and any(k in options and judge(case,options[k]) for k in group)
                    for group in card["joint_covers"])
            if not right:
                reasons[choice["root_cause"]] += 1
            if arm == "events":
                c["with_transition"] += sample["status"] == "toward_disabled"
                lengths[len(body["observations"][-1]["spans"][0]["text"])] += 1
        complete += comparable == 3
        observed += comparable > 0
    print("AUDIT coverage", dump(dict(complete=complete, any_valid=observed, planned=len(samples))))
    for arm, values in counts.items():
        print("AUDIT", arm, dump(values))
    print("AUDIT wrong_mechanisms_by_slot", dump(reasons))
    print("AUDIT cited_tools_by_slot", dump(cited_tools))
    print("AUDIT event_section_lengths", dump(lengths))


def main():
    with TemporaryDirectory() as tmp:
        extract(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz", Path(tmp))
        samples, _, replies = check(Path(tmp))
        verify_prefix(replies)
    cards = prepare_comparisons(samples)
    sys.path.insert(0, str(base.gap.REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    def judge(case, candidate):
        gt = load_ground_truth(base.gap.REPO/"process-label/boutique"/case[0], case[1])
        if not gt.get("fault_object") or not gt.get("root_cause"):
            raise ValueError("Missing evaluation label")
        return bool(prediction_scores([candidate], gt)["JRA"])
    preview(samples, len(replies))
    analyze(samples, replies, judge, cards)


if __name__ == "__main__":
    main()
