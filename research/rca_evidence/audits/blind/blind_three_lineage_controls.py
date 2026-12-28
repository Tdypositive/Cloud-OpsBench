"""Supplementary comparisons on existing calls only. No model and no new scores."""
from pathlib import Path
import json
import os

from blind_event_register import inputs
from blind_event_repeat import repeated
from blind_event_repeat_score import readback
from blind_event_preview import views
from blind_event_evidence import orders
from blind_three_arm import prompts, parse
from blind_three_main import ledger
from blind_node_review import digest
from branch_ledger import need


def controls(slots):
    tmp = Path(os.environ["RUNNER_TEMP"])
    _, doc, _ = ledger()
    out = {}
    for tag, builder, file in (("59", inputs, "experiments/results/BLIND_EVENT_RESULTS.json"),
                               ("60", repeated, "experiments/results/BLIND_EVENT_REPEAT_RESULTS.json")):
        meta = json.loads((Path(__file__).resolve().parents[2]/file).read_bytes())
        _, replies = readback(tmp, tag, builder(tmp/"saved.tar.gz"), meta["plan"], str(meta["run"]), doc)
        bank = {p["prompt_sha256"]: p["text"] for p in replies}
        for row, arm, key, _ in slots[:18]:
            if arm != "A" or key not in bank:
                continue
            body = row["body"]
            seq = orders(body["observations"][-1])
            answer = dict(full=parse(row, "A", bank[key])["choice"])
            if seq:
                masked = views(body, seq[-1]["state"])[0]
                other = digest(prompts(masked, row["focus"])["A"])
                need(other != key and other in bank, "Historical masked input mismatch")
                answer["masked"] = parse(dict(row, body=masked), "A", bank[other])["choice"]
            alias = {p["id"]:i for i,p in enumerate(body["candidates"], 1)}
            out.setdefault(row["prefix"], {})[tag] = {k:alias.get(v) for k,v in answer.items()}
    return out


def substitution(groups, options, ids, pick, members, sources):
    """Enumerate substitutions within the displayed candidates, never use correctness."""
    same = [key for key, p in ids.items() if key != pick and p["root_cause"] == ids[pick]["root_cause"]
            and p["fault_object"] != ids[pick]["fault_object"]]
    result = []
    for alt in same:
        replaced = tuple(sorted(alt if k == pick else k for k in members))
        valid = pick in members and replaced in groups
        proof = valid and frozenset(sources) in options[replaced]
        result.append(dict(position=list(ids).index(alt)+1, group=valid, sources_sufficient=proof))
    return result
