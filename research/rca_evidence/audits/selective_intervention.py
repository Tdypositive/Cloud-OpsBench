"""Offline, fixed-reference prefixes. Never follow a changed prompt with a model.

Compare proactive reads, measure only the comparison text and serialized
automatic receipt arrays, and simulate ONE snapshot transition per observed
proposal. No attempt is made to simulate a new draft, review or submission.
Run without arguments to freeze JSONL, then pass the file to score it.
"""
from collections import Counter
from contextlib import nullcontext
from hashlib import sha256
import json
from pathlib import Path
import sys
from unittest.mock import patch

import replay_link_context as rc
from asrs_bounded import graded_decide, qualified_alternative
from asrs_node_scope import assess_nodes
from asrs_selective import direct
from asrs_stop import choose
from route_selectivity import probe
from snapshot_read_plan import snapshot_read_plan


def proposal(identity):
    cause, target = identity.split("@", 1)
    return dict(root_cause=cause, fault_object=target)


def transition(ledger, registry, identity):
    rows = rc.evaluate_snapshot_candidates(ledger, [proposal(identity)], ledger.component,
                                           ledger.rules, observable=True)
    rows = assess_nodes(ledger, rows, identity)
    plan, action = snapshot_read_plan(
        rows, identity, ledger, registry, set(), None, "cdea", investigate_competitors=True,
        include_material_rivals=True, multi_candidate=True, include_semantic_sources=False,
        material_only=True)
    gate = graded_decide(rows, proposed=identity, format_valid=True, observable=True,
                         next_action=action, competition=plan.get("competition_gaps"))
    alternative = None
    if gate["decision"] == "abstain" and gate.get("terminal_status") == "stalled":
        alternative = qualified_alternative(rows, identity, observable=True)
    if (action is None and plan["selected"] is None and direct(gate)
            and direct(graded_decide(rows, proposed=identity, format_valid=True, observable=True))):
        move = "direct"
    else:
        move = choose(gate, draft_fresh=True, adaptive_review=True, alternative=alternative,
                      read_available=bool(action and plan["selected"])).action.value
    target = None
    if move == "repair":
        target = alternative["root_cause"] + "@" + alternative["fault_object"]
    return dict(move=move, repair=target, qualified=gate["decision"] == "accept",
                tool=action["tool"] if action else None)


def arm(path, family, prior):
    directory = rc.ROOT / "benchmark/boutique" / family / path.parent.name
    registry = rc.build_tool_registry(rc.create_k8s_tools(str(directory), system="boutique",
                                                         fault_category=family))
    render = rc.render_cdea_context
    metrics = Counter()
    findings = {}

    def capture(ledger, engine):
        text = render(ledger, engine)
        if not text and any(e["status"] == "observed" and not e.get("error") for e in ledger.entries):
            # With no compact block, the old shorter rendering was the
            # static mechanism guidance. Check it contains no observation.
            old = render(ledger, engine, compact=False)
            from cdea_mechanism_context import comparison_context
            assert old == comparison_context(ledger, [])
            if prior:
                text = old
            else:
                metrics["empty_guidance_removed"] += 1
                metrics["empty_chars_removed"] += len(old)
        metrics["prefixes"] += 1
        metrics["comparison_chars"] += len(text)
        automatic = [dict(ref=e["step"], tool=e["tool"], arguments=e["args"],
                          observation=ledger.raw(e["step"])) for e in ledger.entries if e["step"] < 0]
        if automatic:
            metrics["receipt_array_chars"] += len(json.dumps(automatic, ensure_ascii=False, separators=(",", ":")))
        return text

    def inspect(ledger):
        findings["gates"] = probe(ledger)
        findings["moves"] = {h: transition(ledger, registry, h) for h in findings["gates"]}

    control = (patch("asrs_scheduling.defer_inventory_discovery", return_value=False)
               if prior else nullcontext())
    with control, patch.object(rc, "render_cdea_context", capture):
        trace = rc.replay(json.loads(path.read_bytes())["diagnostic_trace"], registry,
                          "boutique", True, observe=inspect)
    return dict(metrics=metrics, reads=trace["reads"], verdicts=trace["verdicts"],
                visible=[f["visible_candidates"] for f in trace["frames"]], **findings)


def freeze():
    for family in ("service", "runtime", "scheduling", "performance"):
        root = rc.ROOT / "golden-trajectory/boutique" / family
        for path in sorted(root.glob("*/path1.json"), key=lambda p: int(p.parent.name)):
            row = dict(case=family + "/" + path.parent.name, prior=arm(path, family, True),
                       selective=arm(path, family, False))
            print(json.dumps(row, sort_keys=True))


def tally(row, gt, counts):
    from evaluation import prediction_scores
    a, b = row["prior"], row["selective"]
    assert a["metrics"]["prefixes"] == b["metrics"]["prefixes"]
    counts["cases"] += 1
    for name, data in (("prior", a), ("selective", b)):
        counts[name + "_reads"] += len(data["reads"])
        counts[name + "_raw_chars"] += sum(r["chars"] for r in data["reads"])
        for k, value in data["metrics"].items():
            counts[name + "_" + k] += value
    for key in ("reads", "verdicts", "visible", "gates", "moves"):
        counts["changed_" + key] += a[key] != b[key]
    if a["reads"] != b["reads"]:
        assert [r for r in a["reads"] if r["tool"] != "GetClusterConfiguration"] == b["reads"]
        assert len(a["reads"]) == len(b["reads"]) + 1
    def matches(h):
        return bool(prediction_scores([proposal(h)], gt)["JRA"])
    for h, item in b["moves"].items():
        group = "correct" if matches(h) else "wrong"
        counts[group] += 1
        counts[group + "_qualified"] += item["qualified"]
        counts[group + "_" + item["move"]] += 1
        if item["repair"]:
            counts[group + "_to_correct"] += matches(item["repair"])
        if item != a["moves"].get(h):
            counts["new_" + item["move"] + "_" + str(item["tool"])] += 1
    # Require both alternatives to have B and M on the exact same object.
    strong = [h for h, g in b["gates"].items() if g["supported"].startswith("BM")]
    right = [h for h in strong if matches(h)]
    wrong = [h for h in strong if not matches(h) and
             any(h.split("@", 1)[1] == r.split("@", 1)[1] for r in right)]
    if wrong:
        counts["paired_BM"] += 1
        counts["paired_BM_all_wrong_repaired_correctly"] += all(
            b["moves"][h]["repair"] in right for h in wrong)
        counts["paired_BM_any_wrong_qualified"] += any(b["moves"][h]["qualified"] for h in wrong)


def score(path):
    from evaluation import load_ground_truth
    raw = path.read_bytes()
    print("FROZEN_INTERVENTION", sha256(raw).hexdigest(), flush=True)
    rows = [json.loads(line) for line in raw.splitlines()]
    assert len(rows) == len({r["case"] for r in rows})
    groups = {}
    for row in rows:
        family, number = row["case"].split("/")
        gt = load_ground_truth(rc.ROOT / "process-label/boutique" / family, number)
        tally(row, gt, groups.setdefault(family, Counter()))
    assert {k:c["cases"] for k,c in groups.items()} == dict(service=54, runtime=45, scheduling=164, performance=29)
    total = Counter()
    for family, counts in groups.items():
        total.update(counts)
        print("INTERVENTION", family, json.dumps(counts, sort_keys=True))
    print("INTERVENTION all", json.dumps(total, sort_keys=True), flush=True)
    assert not any(total["changed_" + k] for k in ("verdicts", "gates", "visible"))
    assert not total["wrong_qualified"] and not total["correct_repair"]
    assert total["wrong_repair"] == total["wrong_to_correct"]


if __name__ == "__main__":
    score(Path(sys.argv[1])) if len(sys.argv) > 1 else freeze()
