"""Phase 64. Replay frozen development inputs only. No model or scoring labels."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from adapters import REPO, engine
from blind_contrast import project, rebuild
import blind_event_coverage as census
from blind_event_coverage import require
from blind_event_evidence import covers, orders, packet
from blind_event_preview import views
from blind_node_review import digest, dump
from cdea_node_probe import opportunity
from cdea_online_state import OnlineLedger
from cdea_placement_contrast import comparisons
from evidence_binding import Source, evaluate, exhaustive, node_request


def recover(rows, rt, rules, registry):
    """Run both the existing coverage validator and planner on the same subset."""
    names = {r["arguments"].get("namespace") for r in rows if r["arguments"].get("namespace")}
    if len(names) != 1:
        return [], None
    ledger = OnlineLedger(next(iter(names)), rt.component, rules)
    for r in rows:
        ledger.append(SimpleNamespace(step_id=r["step"], action_name=r["tool"],
                                      action_input=r["arguments"], error=None,
                                      observation="".join(s["text"] for s in r["spans"])))
        if ledger.entries[-1]["status"] != "observed":
            return [], None
    if ledger.state.get("conflicts") or ledger.state.get("conflicting_pods"):
        return [], None
    return comparisons(ledger, ledger.evaluated), opportunity(ledger, registry)


def reconstruct(before, rt, rules, registry):
    contrasts, offer = recover(before["observations"], rt, rules, registry)
    card = covers(project(before, contrasts))
    if not offer:
        return card, None
    wire = offer["wire"]
    request = node_request(before, offer["scope"], wire["tool"], wire["arguments"])
    require(offer["node"] == wire["arguments"]["name"], "Inconsistent proposal")
    return card, (request.scope, request.tool, request.arguments, request.predicate)


def restore_inputs(root, rt, samples):
    """Record by prompt digest without altering phase 63 replay or reading its labels."""
    seen = {}
    original = census.event_body

    def collect(*args):
        body, uid = original(*args)
        require(seen.setdefault(uid, body) == body, "Digest collision")
        return body, uid

    with patch.object(census, "event_body", collect):
        encoded = census.freeze(root, rt, samples)
    prior = json.loads((Path(__file__).resolve().parents[2]/"experiments/results/EVENT_COVERAGE_RESULTS.json").read_bytes())
    require(digest(encoded) == prior["main"]["frozen"]["sha256"], "Phase 63 replay changed")
    bank, sources, negative = {}, defaultdict(set), {}
    for s in samples:
        text = census.line_view(s["prompts"][-1])
        body = json.loads(text[len(census.INSTRUCTION):])
        uid = digest(packet(body))
        bank[uid] = (tuple(s["case"]), body)
        sources[uid].add("panel")
    for kind, cell, case, uid in json.loads(encoded):
        if kind == "after_target_cells":
            require(bank.setdefault(uid, (tuple(case), seen[uid])) == (tuple(case), seen[uid]),
                    "Overlapping panel drift")
            sources[uid].add("target")
            if cell.startswith("over_capacity/"):
                sources[uid].add("overflow")
        if kind == "after_wide_cells" and cell.startswith("not_joint/"):
            negative[uid] = (tuple(case), seen[uid])
    require(len(bank) == 22 and len(negative) == 77 and sum("overflow" in s for s in sources.values()) == 2,
            "Unexpected panel")
    return bank, sources, negative


def local_check(before, expected, scope, node, raw, state):
    body, uid = census.event_body(before, node, raw, state)
    event = body["observations"][-1]
    source = Source.capture(before, scope, event["tool"], event["arguments"], event["step"], raw)
    claim = max(orders(event), key=lambda x: len(x["lines"]), default=None)
    checked = evaluate(expected, source, body, claim)
    require(checked["trigger"] == checked["symptom_link"] == "unknown", "Overclaim")
    require(checked["local"] == {"single": "single", "empty": "unknown",
            "toward_enabled": "challenges", "toward_disabled": "supports"}[state], "Local drift")
    return uid, body, source, claim, checked


def matched(before, target_id, registry, expected, node, nodes):
    cache, _ = census.scan(registry)
    require(set(nodes) <= cache.keys() and node in nodes, "Missing inventory item")
    target_state = cache[node][0]
    rows, counts = defaultdict(list), Counter()
    for name in nodes:
        state, raw = cache[name]
        if state not in census.USABLE:
            counts["excluded_" + state] += 1
            continue
        uid, body, source, claim, result = local_check(before, expected, expected.scope, name, raw, state)
        same = name == node
        ordered = state in census.DIRECTIONS
        require(result["relation"] == ("matched" if same else "other_request"), "Wrong question")
        require((result["answer"] != "unknown") == (same and ordered), "Improper resolution")
        counts["local_order"] += int(ordered)
        counts["resolved"] += int(result["answer"] != "unknown")
        counts["views"] += 1
        if same:
            require(uid == target_id, "Cannot reproduce target")
            rows["target"].append(uid)
            counts["target_" + state] += 1
            if ordered:
                reduced, _ = views(body, state)
                remaining, = orders(reduced["observations"][-1])
                weak = evaluate(expected, source, reduced, remaining)
                hidden = evaluate(expected, source, reduced, claim)
                require(weak["local"] == "single" and weak["answer"] == "unknown"
                        and hidden["local"] == "unsupported" and hidden["answer"] == "unknown",
                        "Hidden row restored")
                rows["masked"].append(digest(packet(reduced)))
        elif ordered:
            counts["other_order"] += 1
            forged = evaluate(expected, source, body, dict(claim, node=node))
            require(forged["local"] == "unsupported" and forged["answer"] == "unknown", "Relabel leak")
            if state != target_state and target_state in census.DIRECTIONS:
                rows["opposite"].append(uid)
        else:
            rows["natural"].append(uid)
            counts["other_" + state] += 1
    require(rows["target"] == [target_id], "Target not counted")
    return dict(rows), counts


def count_capacity(stats, result):
    stats["prefixes"] += 1
    stats["subsets"] += result["subsets"]
    stats["subset_only"] += result["subset_only"]
    for k in ("joint", "joint_and_target"):
        metric = result[k]
        stats[k + "_valid"] += metric["valid"]
        stats[k + "_min_" + str(metric["minimum"])] += 1
        stats[k + "_unique"] += int(metric["minima"] == 1)
        for value in metric["tools"]:
            stats[k + "_tools_" + value] += 1
    stats["minimum_differs"] += int(result["joint"]["minimum"] != result["joint_and_target"]["minimum"])


def compare_anchors(pairs):
    anchors = [(c, r) for c, r in pairs if r.get("masked")]
    comparison = {}
    for tag in ("masked", "opposite", "natural", "all_three"):
        picked = [(c, r) for c, r in anchors if (r.get(tag) if tag != "all_three" else
                  all(r.get(k) for k in ("masked", "opposite", "natural")))]
        comparison[tag] = dict(prefixes=len(picked), cases=len({c for c, _ in picked}))
        if tag != "all_three":
            comparison[tag]["pairs"] = sum(len(r[tag]) for _, r in picked)
    return comparison


def audit(root, rt, samples):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    bank, sources, negative = restore_inputs(root, rt, samples)
    rules = rt.component.load_rules()
    metrics, sets, local = defaultdict(Counter), defaultdict(set), Counter()
    pairs, overflow, manifests = [], [], []
    for uid, (case, body) in sorted(bank.items()):
        registry = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                                                        system="boutique", fault_category=case[0]))
        before = dict(body, observations=body["observations"][:-1])
        def build(b):
            return reconstruct(b, rt, rules, registry)
        groups, goal = build(before)
        require(groups and groups == covers(rebuild(before, rt.component, rules)), "Unrecovered joint cover")
        require(goal is not None, "Missing pre-read target")
        scope, tool, args, _ = goal
        name = json.loads(args)["name"]
        expected = node_request(before, scope, tool, json.loads(args))
        capacity = exhaustive(before, build)
        require((capacity["joint"]["minimum"] > 3) == ("overflow" in sources[uid]), "Capacity drift")
        for tag in sources[uid] | {"union"}:
            count_capacity(metrics[tag], capacity)
            sets[tag].add(case)
        if "overflow" in sources[uid]:
            overflow.append(capacity)
        # Replay only fresh node descriptions from the visible inventory.
        def raw(step):
            item, = [r for r in before["observations"] if r["step"] == step]
            return "".join(s["text"] for s in item["spans"])
        entries = [dict(step=r["step"], tool=r["tool"], status=r["status"], args=r["arguments"])
                   for r in before["observations"]]
        reason, nodes = census.visible_nodes(SimpleNamespace(entries=entries, raw=raw))
        require(reason == "available", "Invisible inventory")
        arms, counts = matched(before, uid, registry, expected, name, nodes)
        local.update(counts)
        pairs.append((case, arms))
        manifests.append(arms)
    for tag in metrics:
        metrics[tag]["cases"] = len(sets[tag])

    # Distinct node views can share one pre-read prefix. Enumerate it once.
    by_prefix = defaultdict(list)
    for case, body in negative.values():
        before = dict(body, observations=body["observations"][:-1])
        by_prefix[dump(before)].append(case)
    neg = Counter(views=len(negative), prefixes=len(by_prefix), cases=len({c for c, _ in negative.values()}))
    for text, cases in by_prefix.items():
        def control(b):
            return covers(rebuild(b, rt.component, rules)), None
        before = json.loads(text)
        require(not control(before)[0], "Positive cover among controls")
        result = exhaustive(before, control)
        require(result["joint"]["valid"] == 0, "Unsupported complete view")
        neg["subsets"] += result["subsets"]
        neg["subset_only"] += result["subset_only"]
        neg["affected_prefixes"] += int(result["subset_only"] > 0)
        neg["affected_views"] += len(cases) * int(result["subset_only"] > 0)
    return dict(metrics, overflow_details=overflow, local=local, contrasts=compare_anchors(pairs),
                negative=neg, manifest=dict(model_calls=0, labels_read=0, sha256=digest(dump(manifests)),
                                           cases=len(sets["union"]), inputs=len(manifests)))


def main():
    from reconcile_blind import extract
    from blind_review_batch import verified
    with TemporaryDirectory() as tmp:
        extract(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz", Path(tmp))
        samples = json.loads((Path(tmp)/"views.json").read_bytes())
        verified(samples)
    with TemporaryDirectory() as tmp, engine(REPO) as rt, redirect_stdout(StringIO()):
        result = audit(Path(tmp), rt, samples)
    for name, value in sorted(result.items()):
        print("AUDIT64", name, dump(value))


if __name__ == "__main__":
    main()
