"""Phase 70: revisit raw-name matching and measure verifier selectivity offline."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
from itertools import permutations
from types import SimpleNamespace

from adapters import REPO, engine
from blind_node_review import dump
from blind_three_arm import parse
from blind_three_lineage import flag, node_match
from blind_three_continuation import main
from branch_ledger import need
import review_candidate_gap as gap


def signatures(ledger, candidates):
    evaluated = gap.candidate_view(ledger, candidates)
    return {p["id"]:flag(evaluated, p) for p in candidates}


def supported(states):
    return {key for key, v in states.items() if v[:2] == ["supported","supported"]}


def measure(row, rt, rules):
    body, focus = row["body"], row["focus"]
    prior = body["observations"][:-1]
    namespaces = {s["arguments"]["namespace"] for s in prior if s["arguments"].get("namespace")}
    need(len(namespaces)==1, "Ambiguous resource scope")
    ledger = gap.OnlineLedger(next(iter(namespaces)), rt.component, rules)
    for step in prior:
        ledger.append(SimpleNamespace(step_id=step["step"], action_name=step["tool"],
                      action_input=step["arguments"], observation="".join(s["text"] for s in step["spans"]),
                      error=None))
        need(ledger.entries[-1]["status"]=="observed", "Unusable observation")
    candidates = body["candidates"]
    states = signatures(ledger, candidates)
    need(len(states) == len(candidates) and all(states.values()), "Candidate mismatch")
    count = 0
    for order in permutations(candidates):
        need(signatures(ledger, list(order)) == states, "Verification depends on order")
        count += 1
    groups = row["audit"].groups
    members = {k for g in groups for k in g}
    typed = {p["id"] for p in candidates if node_match(p["fault_object"],focus)=="typed"}
    raw = {p["id"] for p in candidates if node_match(p["fault_object"],focus)=="bare"}
    rivals = {p["id"] for p in candidates if p["id"] in members and
              any(q["id"] in typed and p["root_cause"] == q["root_cause"] for q in candidates)}
    return dict(typed=typed, bare=raw, same_mechanism=rivals, group=members, BM=supported(states)), count


def audit(slots, replies, judge):
    texts = {a["prompt_sha256"]:a["text"] for a in replies}
    rows = [r for r,a,*_ in slots if a=="A"]
    tested = {}
    with engine(REPO) as rt, redirect_stdout(StringIO()):
        rules = rt.component.load_rules()
        for r in rows:
            tested[r["prefix"]] = measure(r, rt, rules)
    need(len(tested)==22, "Lost frozen prefix")
    counts = defaultdict(Counter)
    trace = defaultdict(Counter)
    total = Counter()
    for row in rows:
        sets,n = tested[row["prefix"]]
        total["permutations"] += n
        total["candidates"] += len(row["body"]["candidates"])
        truth = {p["id"] for p in row["body"]["candidates"] if judge(row["case"],p)}
        need(len(truth)==1,"Wrong truth coverage")
        for label, ids in sets.items():
            counts[label].update(dict(nonempty=int(bool(ids)), covered=int(bool(ids & truth)),
                                      single=int(len(ids)==1), alternatives=len(ids-truth),
                                      lead_in=int(row["lead"]["id"] in ids)))
        total["same_group_as_BM"] += int(sets["group"] == sets["BM"])
    for row, arm, key, _ in slots:
        if key not in texts:
            continue
        sets = tested[row["prefix"]][0]
        pick = parse(row,arm,texts[key])["choice"]
        p = next(p for p in row["body"]["candidates"] if p["id"] == pick)
        hit = judge(row["case"],p)
        for label in (arm, "combined"):
            trace[label].update(dict(n=1, typed=int(pick in sets["typed"]), right=int(hit),
                 bm_right=int(pick in sets["BM"] and hit), bm_wrong=int(pick in sets["BM"] and not hit),
                 outside_right=int(pick not in sets["BM"] and hit), outside_wrong=int(pick not in sets["BM"] and not hit)))
    print("AUDIT70 panel",dump(dict(total=total, counts=counts, selected=trace)))


if __name__ == "__main__":
    main(supplement=audit)
