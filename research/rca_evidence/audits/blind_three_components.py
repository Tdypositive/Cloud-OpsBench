"""Phase 68 supplementary component transitions on independently bound answers."""
from collections import Counter, defaultdict

from blind_event_evidence import orders
from blind_three_arm import parse, score
from branch_ledger import need


def transitions(slots, replies, grades):
    texts = {v["prompt_sha256"]: v["text"] for v in replies}
    matrix = defaultdict(dict)
    counts = defaultdict(Counter)
    for r, arm, key, _ in slots:
        if key not in texts:
            continue
        result = parse(r, arm, texts[key])
        counters = [counts[arm]]
        if arm == "C" and result.get("direction") == "verified":
            counters.append(counts["C_verified"])
        for c in counters:
            c["received"] += 1
            c[result["status"]] += 1
        if result["status"] != "selected":
            continue
        p = next(p for p in r["body"]["candidates"] if p["id"] == result["choice"])
        before = grades(r["case"], r["lead"])
        after = grades(r["case"], p)
        loss = bool(before["CA"] and not after["CA"])
        gain = bool(not before["FA"] and after["FA"])
        for c in counters:
            c.update({k: int(after[k]) for k in ("CA", "FA", "JRA")})
            c.update(dict(object_at_risk=int(before["CA"]), mechanism_correctable=int(not before["FA"]),
                          object_lost=int(loss), mechanism_fixed=int(gain), both=int(loss and gain)))
        if arm in "BC" and orders(r["body"]["observations"][-1]):
            matrix[r["prefix"]][arm] = (after, loss)
    paired = counts["ordered_BC"]
    for pair in matrix.values():
        if set(pair) != {"B", "C"}:
            continue
        paired["both_selected"] += 1
        (b, bl), (c, cl) = pair["B"], pair["C"]
        if b["FA"] and c["FA"]:
            paired["both_mechanisms_right"] += 1
            paired[("neither_lost", "C_lost", "B_lost", "both_lost")[2*bl+cl]] += 1
        elif b["FA"] or c["FA"]:
            paired["only_B_mechanism" if b["FA"] else "only_C_mechanism"] += 1
        else:
            paired["both_mechanisms_wrong"] += 1
    return counts


def combine(slots, prior, new, grades):
    need(len(slots) == 66 and len(prior) == 12 and len(new) <= 53, "Unexpected batch sizes")
    for seq, stream in ((slots[:12], prior), (slots[13:], new)):
        need([(s[2], s[3]) for s in seq[:len(stream)]] ==
             [(r["prompt_sha256"], r["payload_sha256"]) for r in stream], "Non-prefix or wrong batch")
    def judge(case, candidate):
        return bool(grades(case, candidate)["JRA"])
    seen = prior + new
    texts = {r["prompt_sha256"]: r["text"] for r in seen}
    units = Counter()
    for row, arm, key, _ in slots:
        if parse(row, arm, texts.get(key))["status"] in ("selected", "abstain"):
            units[row["prefix"]] += 1
    complete = {k for k, n in units.items() if n == 3}
    joint = [s for s in slots if s[0]["prefix"] in complete]
    keys = {s[2] for s in joint}
    observed = score(joint, [r for r in seen if r["prompt_sha256"] in keys], judge)
    need(slots[12][2] not in texts and len(complete) <= 21, "Historical timeout replaced")
    return dict(complete_inputs=len(complete), complete_cases=len({s[0]["case"] for s in joint}),
                complete_only=observed, phase66=transitions(slots[:12], prior, grades),
                phase68=transitions(slots[13:], new, grades),
                combined=transitions(slots, seen, grades))
