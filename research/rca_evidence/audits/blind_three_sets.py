"""Post-hoc candidate set sizes and object identity. No new predictions."""
from collections import Counter
import json
import os
from pathlib import Path
import sys

from adapters import REPO
from blind_node_review import dump
from blind_three_arm import parse
from blind_three_partial import prefix
from blind_three_roles import prepare
from blind_three_main import inputs as original
from blind_three_replay import headroom
from branch_ledger import need


def subsets(row, normalize):
    ids, roles = prepare(row)
    lead_object = normalize(row["lead"]["fault_object"])
    focus = normalize(row["focus"])
    need(lead_object and focus, "Missing object")
    objects = {k: normalize(v["fault_object"]) for k, v in ids.items()}
    group = {k for k, v in roles.items() if v}
    same = {k for k, v in objects.items() if v == lead_object}
    return dict(group=group, same=same, both=same & group,
                focus={k for k, v in objects.items() if v == focus})


def summarize(rows, views, grades):
    out = {name: Counter() for name in ("all", "lead_wrong", "lead_right")}
    for row, view, truth in zip(rows, views, grades, strict=True):
        lead = row["lead"]["id"]
        need(truth and truth <= {p["id"] for p in row["body"]["candidates"]}, "Unbound truth")
        c = Counter(n=1)
        for name, keys in view.items():
            c[name+"_size_"+str(len(keys))] += 1
            c[name+"_covered"] += int(bool(keys & truth))
            c[name+"_lead"] += int(lead in keys)
            c[name+"_unique_right"] += int(len(keys) == 1 and keys <= truth)
        out["all"].update(c)
        out["lead_right" if lead in truth else "lead_wrong"].update(c)
    return out


def observed(slots, replies, views, normalize):
    out = {name: Counter() for name in "ABC"}
    texts = {v["prompt_sha256"]: v["text"] for v in replies}
    for row, arm, key, _ in slots:
        if key not in texts:
            continue
        choice = parse(row, arm, texts[key])
        need(choice["status"] == "selected", "Changed phase 66 choice set")
        pick, c = choice["choice"], out[arm]
        c["n"] += 1
        view = views[row["prefix"]]
        for name in view:
            c[name] += int(pick in view[name])
        if pick not in view["same"]:
            c["changed_object"] += 1
            c["changed_to_focus"] += int(pick in view["focus"])
            if choice.get("direction") == "verified":
                c["verified_and_changed_to_focus"] += int(pick in view["focus"])
            ids = {p["id"]: p for p in row["body"]["candidates"]}
            mechanism = normalize(ids[pick]["root_cause"])
            alternatives = {k for k in view["both"] if normalize(ids[k]["root_cause"]) == mechanism}
            c["same_mechanism_in_intersection"] += int(bool(alternatives))
    return out


def main():
    tmp = Path(os.environ["RUNNER_TEMP"])
    slots, _, _ = original(tmp/"saved.tar.gz")
    replies, _ = prefix(tmp, slots)
    rows = [r for r, a, *_ in slots if a == "A"]
    sys.path.insert(0, str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, normalize_text, prediction_scores
    views = [subsets(row, normalize_text) for row in rows]
    chosen = observed(slots, replies, dict(zip([r["prefix"] for r in rows], views)), normalize_text)
    labels = {c: load_ground_truth(REPO/"process-label/boutique"/c[0], c[1]) for c in {r["case"] for r in rows}}
    def judge(c, p):
        return bool(prediction_scores([p], labels[c])["JRA"])
    home = Path(__file__).resolve().parents[1]
    prior = json.loads((home/"experiments/results/THREE_ARM_FREEZE.json").read_bytes())
    need(headroom(rows, judge) == prior["headroom"], "Frozen ceiling drift")
    grades = [{p["id"] for p in r["body"]["candidates"] if judge(r["case"], p)} for r in rows]
    print("AUDIT67 sets", dump(dict(panel=summarize(rows, views, grades), received=chosen)))


if __name__ == "__main__":
    main()
