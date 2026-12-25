"""Phase 63. Development-only coverage, never an online selector."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
import csv
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from adapters import REPO, engine
from blind_contrast import rebuild
from blind_design import line_view
from blind_event_evidence import packet, orders, support
from blind_node_review import before_read, digest, dump, event_observation, INSTRUCTION
from cdea_node_probe import node_history, opportunity
from cdea_online_state import OnlineLedger
from cdea_placement_contrast import comparisons
from knowledge_path_audit import histories, restore
from observation_helpers import cluster_snapshot, response_status
import review_candidate_gap as gap
from score_frozen_gates import locate


DIRECTIONS = ("toward_enabled", "toward_disabled")
USABLE = DIRECTIONS + ("single", "empty")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def status(raw, node):
    if response_status(raw) != "observed":
        return "unavailable"
    result = node_history(raw, node)
    if result["status"] == "no_pair":
        return "single" if result["rows"] else "empty"
    return result["status"]


def key(case):
    return digest("boutique/" + "/".join(case))[:20]


def groups(rows, labels):
    """Cases count once per stratum, even with multiple histories or nodes."""
    result = {}
    for name, cases in sorted(rows.items()):
        mechanisms = Counter(labels[c] for c in set(cases))
        result[name] = [len(cases), sum(mechanisms.values()), len(mechanisms),
                        max(mechanisms.values(), default=0)]
    return result


def cohort(root, samples):
    restore(root, include=lambda p: p.name in {"trace.json", "model.jsonl", "plan.json"})
    stats = Counter()
    records = defaultdict(list)
    for path, ns, steps in histories(root, stats, include_path=True):
        case = locate(path)
        if case is not None:
            records[case].append((ns, steps, json.loads(path.read_text())["question"]))
    with (Path(__file__).resolve().parents[1]/"exposure_inventory.csv").open() as f:
        index = {r["id"]: r for r in csv.DictReader(f)}
    expected = {k: int(r["aligned_replays"]) for k, r in index.items() if r["aligned_replays"] != "?"}
    require(stats["traces"] == 112 and sum(expected.values()) == 107 and len(expected) == 81
            and expected == {key(c): len(rows) for c, rows in records.items()}, "Replay set changed")
    old = {tuple(s["case"]) for s in samples}
    cases = old | set(records)
    require(len(samples) == 16 and len(old) == 10 and len(cases) == 87, "Panel changed")
    require(all((index[key(c)]["role"], index[key(c)]["system"]) == ("development", "boutique")
                for c in cases), "Not a registered development case")
    return records, old, cases


def names(raw):
    # The snapshot adapter can return a decoded object. Match selection_dispatch.
    parsed = cluster_snapshot(raw if isinstance(raw, str) else json.dumps(raw))
    if not parsed or not all(n["name"] for n in parsed["nodes"]):
        return ()
    return tuple(sorted(n["name"] for n in parsed["nodes"]))


def node_read(tool, args):
    return tool == "DescribeResource" and args.get("resource_type") in ("node", "nodes")


def visible_nodes(ledger):
    inventories = {names(ledger.raw(r["step"])) for r in ledger.entries
                   if r["tool"] == "GetClusterConfiguration" and r["status"] == "observed"}
    if len(inventories) != 1 or not next(iter(inventories)):
        return "inventory_unbound", []
    seen = {r["args"].get("name") for r in ledger.entries if node_read(r["tool"], r["args"])}
    remaining = sorted(set(next(iter(inventories))) - seen)
    return ("available" if remaining else "already_read"), remaining


def scan(registry):
    raw = registry["GetClusterConfiguration"]._run()
    entries = {}
    for node in names(raw):
        output = registry["DescribeResource"]._run(resource_type="nodes", name=node)
        entries[node] = (status(output, node), output)
    return entries, type(raw).__name__


def event_body(before, node, raw, state):
    step = min([0] + [r["step"] for r in before["observations"]]) - 1
    item = dict(step=step, tool="DescribeResource", status="observed",
                arguments=dict(resource_type="nodes", name=node),
                spans=[dict(id=f"E{step}.0", text=raw)])
    section = event_observation(item, node)
    whole = dict(before, observations=before["observations"] + [section])
    body = json.loads(line_view(INSTRUCTION + dump(whole))[len(INSTRUCTION):])
    prompt = packet(body)
    claims = orders(body["observations"][-1])
    expected = {"single": 1, "empty": 0}.get(state, 2)
    require(len(claims) == (3 if expected == 2 else expected), "Inconsistent event claims")
    if expected == 2:
        require(claims[-1]["state"] == state, "Inconsistent direction")
    return body, digest(prompt)


def cover_kind(body, ledger, project):
    before = dict(body, observations=body["observations"][:-1])
    if not project(before):
        views = comparisons(ledger, ledger.evaluated)
        if not views:
            return "no_scope"
        if len(views) != 1:
            return "multiple_scopes"
        return "not_projected" if views[0]["joint_cover_without_singleton"] else "not_joint"
    return "joint" if support(body, project) else "over_capacity"


def trace_prefix(steps):
    tools = []
    for step in steps:
        if step["action_type"] == "submit":
            return tools, (step.get("action_input") or {}).get("top_3_predictions")
        if step["action_type"] == "tool":
            tools.append(step)
    return tools, None


def inspect(ledger, registry, question, draft, gate, cache, project, log):
    """The replay path never receives observations from the enumeration."""
    offer = None if gate["decision"] == "accept" else opportunity(ledger, registry)
    log("gate", "accepted" if gate["decision"] == "accept" else "offered" if offer else "no_offer")
    reason, available = visible_nodes(ledger)
    log("inventory", reason)
    if not available and not offer:
        return
    target = gap.scoped_hypothesis(ledger.evaluated, offer["scope"], gap.CORDON) if offer else None
    prior, _ = gap.packet_view(ledger, question, draft)
    _, before = before_read(question, prior["observations"], draft, target)
    focus = offer["node"] if offer else None
    if focus:
        require(focus in available, "Offered node not bound to fresh visible inventory")
    cover = None
    for node in available:
        require(bool(cache), "Snapshot inventory missing for visible node")
        require(node in cache, "Node inventory drift")
        state, raw = cache[node]
        channels = ["wide"] + (["target"] if node == focus else [])
        for channel in channels:
            log(channel + "_raw", state)
        if state not in USABLE:
            why = "unusable_history"
        elif len(before["candidates"]) < 2:
            why = "few_candidates"
        else:
            try:
                body, uid = event_body(before, node, raw, state)
            except ValueError as exc:
                if str(exc) != "Unbound evidence input":
                    raise
                why = "format_excluded"
            else:
                if cover is None:
                    cover = cover_kind(body, ledger, project)
                why = "eligible"
                for channel in channels:
                    log(channel + "_cells", cover + "/" + state, uid)
        for channel in channels:
            log(channel + "_flow", why)


def replay(ns, steps, question, registry, rt, rules, cache, project, log):
    tools, draft = trace_prefix(steps)
    ledger = OnlineLedger(ns, rt.component, rules)
    seen = 0
    for row in tools:
        ledger.append(SimpleNamespace(**row))
        entry = ledger.entries[-1]
        if node_read(entry["tool"], entry["args"]):
            seen += 1
            name = entry["args"].get("name")
            result = status(row["observation"], name) if name and entry["status"] == "observed" else "unavailable"
            log("native_nodes", result)
    log("trace", "with_node_read" if seen else "without_node_read")
    log("draft", "present" if draft else "missing")
    if not draft:
        return
    _, gate, action = gap.plan(ledger, registry, draft)

    def inspect_at(point):
        inspect(ledger, registry, question, draft, gate, cache, project,
                lambda kind, value, uid=None: log(point + "_" + kind, value, uid))

    inspect_at("first")
    extra = 0
    while action and gate["decision"] == "continue":
        _, entry = gap.read_once(ledger, registry, action)
        extra += 1
        if node_read(entry["tool"], entry["args"]):
            log("additional_nodes", status(ledger.raw(entry["step"]), entry["args"]["name"]))
        _, gate, action = gap.plan(ledger, registry, draft)
    log("extra_reads", str(extra))
    inspect_at("after")


def freeze(root, rt, samples):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    records, old, cases = cohort(root, samples)
    rules = rt.component.load_rules()
    project = lambda b: rebuild(b, rt.component, rules)
    items = []
    for case in sorted(cases):
        def log(kind, value, uid=None):
            items.append([kind, value, list(case), uid])

        log("cohort", "panel" if case in old else "outside")
        registry = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                                                        system="boutique", fault_category=case[0]))
        cache, format_name = scan(registry)
        log("inventory_format", format_name)
        log("snapshots", "inventory" if cache else "missing_inventory")
        for state, raw in cache.values():
            log("nodes", state, digest(str(raw)))
        if not any(state in DIRECTIONS for state, _ in cache.values()):
            log("snapshots", "no_valid_order")
        for sample in samples:
            if tuple(sample["case"]) != case:
                continue
            prompt = line_view(sample["prompts"][-1])
            body = json.loads(prompt[len(INSTRUCTION):])
            history = body["observations"][-1]
            node = history["arguments"]["name"]
            state, raw = cache[node]
            require(("no_pair" if state in ("single", "empty") else state) == sample["status"],
                    "Frozen history status drift")
            before = dict(body, observations=body["observations"][:-1])
            require("".join(s["text"] for s in history["spans"]) == raw[raw.index("Events:"):],
                    "Frozen event text drift")
            require(project(before) and support(body, project), "Original joint coverage drift")
            log("original", state, digest(packet(body)))
        for ns, steps, question in records.get(case, []):
            log("history", "linked", digest(dump([ns, steps, question])))
            replay(ns, steps, question, registry, rt, rules, cache, project, log)
    return dump(items)


def summarize(frozen, labels):
    rows = defaultdict(lambda: defaultdict(list))
    unique = defaultdict(set)
    old = {tuple(c) for k, v, c, _ in frozen if k == "cohort" and v == "panel"}
    for kind, value, case, uid in frozen:
        case = tuple(case)
        rows[kind][value].append(case)
        if kind.endswith("_cells") or kind == "original":
            unique[kind].add(uid)
            rows[kind + "_overall"]["eligible"].append(case)
            if case not in old:
                rows[kind + "_overall"]["outside"].append(case)
        if case not in old and (kind == "nodes" or kind.endswith(("_cells", "_raw"))):
            rows["outside_" + kind][value].append(case)
            if kind.endswith("_cells"):
                unique["outside_" + kind].add(uid)
    result = {k: groups(v, labels) for k, v in rows.items()}
    result["unique_prompts"] = {k: len(v) for k, v in unique.items()}
    result["overlap"] = {k: len(v & unique["original"]) for k, v in unique.items() if k != "original"}
    return result


def main():
    from reconcile_blind import extract
    from blind_review_batch import verified
    with TemporaryDirectory() as folder:
        extract(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz", Path(folder))
        samples = json.loads((Path(folder)/"views.json").read_bytes())
        verified(samples)
    with TemporaryDirectory() as folder, engine(REPO) as rt, redirect_stdout(StringIO()):
        frozen = freeze(Path(folder), rt, samples)
    rows = json.loads(frozen)
    cases = {tuple(c) for k, _, c, _ in rows if k == "cohort"}
    require(len(cases) == 87 and sum(k == "original" for k, *_ in rows) == 16, "Unexpected denominator")
    print("AUDIT63 frozen", dump(dict(sha256=digest(frozen), cases=len(cases), unlinked=5,
                                      model_calls=0)), flush=True)
    # Only the frozen development cohort can reach the descriptive label join.
    sys.path.insert(0, str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth
    labels = {c: load_ground_truth(REPO/"process-label/boutique"/c[0], c[1])["root_cause"]
              for c in cases}
    require(all(isinstance(x, str) and x for x in labels.values()), "Incomplete development label")
    result = summarize(rows, labels)
    result["mechanisms"] = groups({"all": sorted(cases)}, labels)
    for name, table in sorted(result.items()):
        print("AUDIT63", name, dump(table))


if __name__ == "__main__":
    main()
