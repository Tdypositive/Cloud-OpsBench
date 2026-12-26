"""Exploratory coverage on exposed development records. Never infer model reactions."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from cdea_gap_guidance import advance
from cdea_quiet_placement import PlacementLedger
from object_trajectory import stage, read, engine, need, REPO


def candidates(ledger):
    pool = []
    for c, info in ledger.evaluated:
        cause, _, target = c.identity.partition("@")
        if info.get("candidate_source") == "observed":
            pool.append((dict(root_cause=cause, fault_object=target),
                         all(c.conditions[k] == "supported" for k in "BM"),
                         all(c.conditions[k] == "supported" for k in "BML"),
                         all(c.conditions[k] == "supported" for k in "BMLX")))
    return pool


def compare_node(ledger, reg, packet, fresh, states):
    """Two isolated branches. Bind a node for inspection only, never a workload."""
    from cdea_actions import select_check
    from cdea_quiet_placement import mixed_domain
    from cdea_node_probe import node_history
    from cdea_gap_guidance import frontier
    from review_candidate_gap import read_once
    basis = packet["check"]["basis"]
    clusters = [(i, c) for i, c in ledger.facts("cluster") if c and i in packet["refs"]]
    if len(clusters) != 1:
        return "ambiguous_inventory"
    ref, cluster = clusters[0]
    pod = dict(ledger.facts("pod"))[basis]
    name = mixed_domain(pod, ledger.raw(basis), cluster)
    if not name:
        return "ambiguous_target"
    request = dict(tool="DescribeResource", arguments=dict(resource_type="nodes", name=name),
                   basis=ref, supports="A same-node transition toward disabled is observed.",
                   challenges="A contrary transition or conflicting state weakens the change hypothesis.")
    direct, _ = select_check([request], ledger, reg)
    if not direct:
        return "not_admissible"
    a, b = fresh(), fresh()
    states["prefix"] = candidates(ledger)
    raw, entry = read_once(a, reg, direct)
    states["direct"] = candidates(a)
    if entry["status"] != "observed":
        return "direct_unobserved"
    _, owner = read_once(b, reg, packet["check"])
    states["owner"] = candidates(b)
    if owner["status"] != "observed":
        return "owner_unobserved"
    rows, reason = frontier(b, reg)
    if reason != "offer":
        return "no_followup"
    second = rows[0]["check"]
    if (second["tool"], second["arguments"]) != (direct["tool"], direct["arguments"]):
        return "different_target"
    after, end = read_once(b, reg, second)
    states["owner_then_node"] = candidates(b)
    if end["status"] != "observed" or after != raw:
        return "different_receipt"
    return "equal_" + node_history(raw, name)["status"]


def inspect(records):
    results = []
    with engine(REPO) as rt:
        from tools.cloudops import create_k8s_tools, build_tool_registry
        rules = rt.component.load_rules()
        for path, case, n, _, _, _ in records:
            trace = read(path)
            reg = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                                                      system="boutique", fault_category=case[0]))
            ledger = PlacementLedger(trace["metadata"]["namespace"], rt.component, rules)
            acq = SimpleNamespace(ledger=ledger, records=[], registry=reg)
            steps = trace["steps"][:n]
            # First offers and reuse only. Old prompts cannot attest a delivered carry.
            for i, s in enumerate(steps[:-1], 1):
                if s["action_type"] == "tool":
                    need(s["step_id"] == i, "Non-contiguous prefix")
                    step = SimpleNamespace(**s)
                    ledger.append(step)
                    advance(acq, [step])
            offers = [r for r in acq.records if r["reason"] == "offer"]
            group = ("+".join(offers[0]["packet"]["goals"]) if offers else
                     "reuse" if any(r["reason"] == "reuse" for r in acq.records) else "none")
            more = any(s["action_type"] == "tool" for s in steps[offers[0]["request"]-1:]) if offers else False
            probe, states = None, {}
            if group in ("owner_binding", "reuse"):
                # Shadow the suppressed placement check as a separate comparison only.
                request = (offers[0] if offers else next(r for r in acq.records if r["reason"] == "reuse"))
                boundary = request["request"] - 1
                def fresh():
                    copy = PlacementLedger(trace["metadata"]["namespace"], rt.component, rules)
                    for s in steps[:boundary]:
                        if s["action_type"] == "tool":
                            copy.append(SimpleNamespace(**s))
                    return copy
                original = fresh()
                packet = request["packet"]
                if group == "reuse":
                    from cdea_quiet_placement import owner_read
                    packet = dict(packet, check=owner_read(original, reg))
                    need(bool(packet["check"]), "Reuse lacked a suppressed owner option")
                probe = group + "_" + compare_node(original, reg, packet, fresh, states)
            results.append((group, len(offers), more, probe, states))
    return results


def summarize(records, results):
    sys.path.insert(0, str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores, evaluate_trajectory, agent_trajectory, load_process_annotation
    groups = defaultdict(Counter)
    cases = defaultdict(set)
    for (path, case, n, draft, _, _), (group, offers, more, probe, states) in zip(records, results, strict=True):
        root = REPO/"process-label/boutique"/case[0]
        gt = load_ground_truth(root, case[1])
        metrics = prediction_scores(draft, gt)
        good = bool(metrics["JRA"])
        obj = bool(metrics["CA"])
        candidate_present = any(prediction_scores([p], gt)["JRA"] for p in draft[1:3])
        process = evaluate_trajectory(load_process_annotation(root, case[1]),
                                      agent_trajectory(dict(steps=read(path)["steps"][:n-1])))
        names = [group, "all", "any_offer" if offers else "without_offer"]
        if probe:
            names.append("probe_" + probe)
            for branch, pool in states.items():
                hits = [(bm, bml, j) for p, bm, bml, j in pool if prediction_scores([p], gt)["JRA"]]
                groups["probe_" + probe].update({
                    branch+"_joint_in_pool": int(bool(hits)),
                    branch+"_joint_BM": int(any(h[0] for h in hits)),
                    branch+"_joint_BML": int(any(h[1] for h in hits)),
                    branch+"_joint_BMLX": int(any(h[2] for h in hits)),
                    branch+"_wrong_BM_present": int(any(bm and not prediction_scores([p], gt)["JRA"]
                                                       for p, bm, _, _ in pool))})
        for name in names:
            cases[name].add(case)
            if not good:
                cases[name + "_errors"].add(case)
            groups[name].update(traces=1, offers=offers, later_tool=int(more), correct=int(good),
                                object_wrong=int(not obj), mechanism_only_wrong=int(obj and not good),
                                process_complete=int(process.process_complete),
                                wrong_with_correct_alternative=int(not good and candidate_present),
                                wrong_complete=int(not good and process.process_complete))
    return {k:dict(v, cases=len(cases[k]), cases_with_errors=len(cases[k+"_errors"]))
            for k,v in sorted(groups.items())}


if __name__ == "__main__":
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        _, records = stage(Path(tmp))
        need(len(records) == 139 and len({r[1] for r in records}) == 96, "Development archive drift")
        results = inspect(records)
        summary = summarize(records, results)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
