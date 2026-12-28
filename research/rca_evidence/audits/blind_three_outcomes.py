"""Aggregate a reconciled phase 66 prefix. No live client or access to other batches."""
from collections import Counter, defaultdict
from itertools import combinations
import json
import os
from pathlib import Path
from statistics import mean
import sys
import tarfile

from adapters import REPO
from blind_event_evidence import orders
from blind_node_review import dump
from blind_three_arm import parse, score
from blind_three_main import inputs, ledger, reconcile, COUNT, ORDER
from blind_three_replay import headroom
from branch_ledger import SELECT, digest, need, paths


def diagnostic(slots, responses, judge):
    """Supplement the locked analysis with case sensitivity and choice shifts."""
    by_key = {r["prompt_sha256"]: r["text"] for r in responses}
    grid = defaultdict(dict)
    for row, arm, key, _ in slots:
        item = parse(row, arm, by_key.get(key))
        pick = item["choice"]
        obs = next((p for p in row["body"]["candidates"] if p["id"] == pick), None)
        hit = int(bool(obs) and judge(row["case"], obs))
        grid[row["prefix"]][arm] = (row["case"], hit, pick, item["status"])
    out = {}
    for left, right in combinations("ABC", 2):
        cases = defaultdict(list)
        shifts = Counter()
        for cell in grid.values():
            c, a, p, l = cell[left]
            d, b, q, r = cell[right]
            need(c == d, "Cross-case comparison")
            cases[c].append(b-a)
            shifts["gain" if b>a else "loss" if b<a else "both_hit" if b else "both_nonhit"] += 1
            if l == r == "selected":
                shifts["both_selected"] += 1
                shifts["changed"] += int(p != q)
        values = list(map(mean, cases.values()))
        leave = [mean(values[:i]+values[i+1:]) for i in range(len(values))] if len(values)>1 else []
        out[right + "_minus_" + left] = dict(shifts, cases=len(values),
            improved=sum(v>0 for v in values), declined=sum(v<0 for v in values),
            tied=sum(v==0 for v in values), leave_min=min(leave, default=None), leave_max=max(leave, default=None))
    return out


def analyze(slots, responses, judge):
    totals = score(slots, responses, judge)
    result = dict(primary=totals["counts"], differences=totals["contrasts"],
                  sensitivity=diagnostic(slots, responses, judge))
    for name, ordered in (("ordered", True), ("empty", False)):
        group = [s for s in slots if bool(orders(s[0]["body"]["observations"][-1])) == ordered]
        keys = {s[2] for s in group}
        received = [r for r in responses if r["prompt_sha256"] in keys]
        result[name] = score(group, received, judge)["counts"]
    for k, row in result["primary"].items():
        for field in ("right", "selected", "compliant", "right_lost", "corrected", "missing"):
            need(row[field] == sum(result[g].get(k, {}).get(field, 0) for g in ("ordered", "empty")), "Stratum mismatch")
    return result


def readback(tmp, slots, pid, run):
    home = Path(paths(SELECT))
    act, doc, balance = ledger()
    a = json.loads((home/"approvals"/(pid+".json")).read_bytes())
    plan = json.loads((home/"plans"/(pid+".json")).read_bytes())
    record = act["authorized_plans"][pid]
    need(record["approval_sha256"] == digest(a) and record["authority"] == "specific-owner-grant"
         and a["plan"] == plan["plan_id"] == pid and a["kind"] == "fixed"
         and a["plan_document_sha256"] == digest(plan) and plan["phase"] == 66
         and plan["input_plan"] == ORDER and plan["serial"] is True and plan["retries"] == 0
         and a["calls"] == record["calls"] == COUNT and a["batch_cap"] == record["batch_cap"],
         "Wrong batch registration")
    with tarfile.open(tmp/"event66.tar.gz", "r:gz") as archive:
        files = [m for m in archive.getmembers() if m.name == "v2-run/replies.jsonl"]
        need(len(files) == 1 and files[0].isfile() and files[0].size < 100_000_000, "Bad archive")
        raw = [json.loads(line) for line in archive.extractfile(files[0])]
    replies, stats = reconcile(slots, a, doc["events"], run, raw)
    need(balance["open_new"] == stats["held"], "Other new open reservation")
    return replies, stats


def main():
    tmp = Path(os.environ["RUNNER_TEMP"])
    slots, _, _ = inputs(tmp/"saved.tar.gz")
    replies, stats = readback(tmp, slots, os.environ["EVENT_PLAN"], os.environ["EVENT_RUN"])
    print("AUDIT66 accounting", dump(stats), flush=True)
    need(stats["held"] == 0 and stats["settled"] == stats["saved"], "Reconciliation incomplete")
    sys.path.insert(0, str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    rows = [r for r, a, *_ in slots if a == "A"]
    labels = {c: load_ground_truth(REPO/"process-label/boutique"/c[0], c[1]) for c in {r["case"] for r in rows}}
    need(len(labels) == 15 and all(v.get("root_cause") and v.get("fault_object")
                                 for v in labels.values()), "Missing label")
    def judge(c, p):
        return bool(prediction_scores([p], labels[c])["JRA"])
    prior = json.loads((Path(__file__).resolve().parents[1]/"experiments/results/THREE_ARM_FREEZE.json").read_bytes())
    need(prior["headroom"] == headroom(rows, judge), "Lead or candidate ceiling drift")
    for name, value in analyze(slots, replies, judge).items():
        print("AUDIT66", name, dump(value))


if __name__ == "__main__":
    main()
