"""Prospective, single-factor comparisons on the frozen development panel. No API calls."""
from collections import Counter
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from blind_design import blocked_requests, line_view
from blind_node_review import INSTRUCTION, digest, dump
from blind_pair_audit import prepare_comparisons, verify_prefix
from blind_review_scoring import bind
from reconcile_blind import base, check, extract

NAMES = ("expanded", "events", "constraints", "lines")
EDGES = ((0, 1), (1, 2), (1, 3))
CONTROL = 1


def build(samples, cards):
    rows = []
    for row, card in zip(samples, cards, strict=True):
        _, b, c = row["prompts"]
        if not b.startswith(INSTRUCTION) or not c.startswith(INSTRUCTION):
            raise ValueError("Unknown prompt")
        before, control = [json.loads(p[len(INSTRUCTION):]) for p in (b, c)]
        if (not control["observations"] or
                before != dict(control, observations=control["observations"][:-1])):
            raise ValueError("Changed candidates or pre-read context")
        # No extra instruction to abstain in a single arm.
        contrast = c
        if card:
            facts = dict(card, interpretation="Within each set the constraints together block every "
                         "displayed node. No member alone does. The snapshot does not identify "
                         "which change initiated the failure.")
            contrast = INSTRUCTION + dump(dict(control, placement_comparison=facts))
        lines = line_view(c)
        recovered = json.loads(lines[len(INSTRUCTION):])
        spans = recovered["observations"][-1]["spans"]
        recovered["observations"][-1]["spans"] = [
            dict(id=spans[0]["id"], text="".join(s["text"] for s in spans))]
        if recovered != control:
            raise ValueError("Line view changed evidence")
        rows.append(dict(case=row["case"], status=row["status"], prompts=[b,c,contrast,lines]))
    return rows


def schedule(rows, prior):
    """Use only receipt availability. The anchor is required for all three comparisons."""
    order = blocked_requests(rows, width=len(NAMES))
    keys = {k for k,_ in order}
    used = [r for r in prior if r["prompt_sha256"] in keys]
    if any(r["status"] not in ("received","failure") for r in used):
        raise ValueError("Unexpected receipt status")
    bound, _ = bind(rows, used)
    unavailable = {k for k,(v,_,_) in bound.items() if v not in ("selected","abstain")}
    eligible = set()
    pairs = Counter()
    for row in rows:
        ids = [digest(p) for p in row["prompts"]]
        for i,j in EDGES:
            if ids[i] == ids[j] or unavailable.intersection((ids[i],ids[j])):
                continue
            eligible.update((ids[i],ids[j]))
            pairs[NAMES[i]+"_to_"+NAMES[j]] += 1
    bank = [(k,p) for k,p in order if k in eligible and k not in bound]
    if any(k in bound for k,_ in bank) or len(bank) != len(eligible-bound.keys()):
        raise ValueError("Inconsistent dispatch plan")
    payload = dict(schema="blind-factors-v1", arms=NAMES, edges=EDGES, source=base.FROZEN,
                   slots=[[digest(p) for p in s["prompts"]] for s in rows],
                   prior=[(r["prompt_sha256"],r["status"]) for r in used],
                   dispatch=[k for k,_ in bank])
    summary = dict(plan=digest(dump(payload)), slots=len(rows)*len(NAMES), unique=len(order),
                   reuse=len(bound)-len(unavailable), unavailable=len(unavailable),
                   skipped_without_pair=len(keys-eligible-bound.keys()), new=len(bank), pairs=pairs,
                   bytes=sum(len(p.encode()) for _,p in bank))
    return bank, used, summary


def prepare(directory):
    samples, _, prior = check(directory)
    verify_prefix(prior)
    bind(samples, prior)
    cards = prepare_comparisons(samples)
    rows = build(samples, cards)
    bank, used, summary = schedule(rows, prior)
    print("FACTORS frozen", dump(summary), flush=True)
    for name, i in zip(NAMES, range(len(NAMES))):
        complete = [s for s in rows if s["prompts"][i] != s["prompts"][CONTROL]]
        print("FACTORS difference",name,dump(Counter(s["status"] for s in complete)))
    return rows, bank, used, summary


def main():
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        extract(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz", directory)
        rows, bank, used, summary = prepare(directory)
        for n in (0, 5, 15, len(bank)):
            available = {k for k,_ in bank[:n]} | {r["prompt_sha256"] for r in used if r["status"]=="received"}
            full = [s for s in rows if all(digest(p) in available for p in s["prompts"])]
            print("FACTORS simulated",n,dump(dict(complete=len(full),cases=len({tuple(s["case"]) for s in full}),
                  strata=Counter(s["status"] for s in full))))


if __name__ == "__main__":
    main()
