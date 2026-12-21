"""Matched node-history controls on the scheduling development trajectories only."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from replay_link_context import ROOT, build_tool_registry, create_k8s_tools, replay
from archive_review_pairs import collect, restore
from cdea_actions import select_check
from cdea_node_history import node_history, opportunity
from cdea_placement_contrast import _scopes, _observed
from asrs_scheduling import check, CORDON, observed_rows, same_read, descriptions
from observation_helpers import cluster_snapshot
from review_candidate_gap import scoped_hypothesis


def compare(ledger, registry):
    chosen = opportunity(ledger, registry)
    if not chosen:
        return off_route(ledger, registry)
    scope = chosen["scope"]
    target = scoped_hypothesis(ledger.evaluated, scope, CORDON)
    source = _observed(ledger)
    matched = [(refs, domain) for _, _, key, _, _, refs, domain, _ in _scopes(ledger, ledger.evaluated)
               if list(key) == scope]
    (refs, domain), = matched
    basis, = [ref for ref in refs if source[ref]["tool"] == "GetClusterConfiguration"]
    assert chosen["node"] in domain
    outcomes = {}
    size = {}
    for node in sorted(domain):
        item = check("DescribeResource", {"resource_type":"nodes","name":node}, basis,
            "Same-node events show a transition to unschedulable.",
            "The current node state or event order contradicts that transition.")
        wire, _ = select_check([item], ledger, registry)
        if not wire:
            assert node != chosen["node"]
            continue
        if node == chosen["node"]:
            assert wire == chosen["wire"]
        with redirect_stdout(StringIO()):
            raw = registry[wire["tool"]]._run(**wire["arguments"])
        outcomes[node] = node_history(raw,node)["status"]
        size[node] = len(raw.encode())
    key = chosen["node"]
    return dict(selected=True, target=target, nodes=len(domain), reads=len(outcomes),
                all_bytes=sum(size.values()), one_bytes=size[key], transition=outcomes[key]=="toward_disabled",
                other=sum(v=="toward_disabled" for n,v in outcomes.items() if n!=key),
                status=outcomes[key])


def off_route(ledger, registry):
    """Apply the same event parser when the targeted probe does not fire."""
    rows = observed_rows(ledger)
    ref, raw = same_read([(e["step"], body) for e, body in rows if e["tool"] == "GetClusterConfiguration"])
    inventory = cluster_snapshot(raw) if raw else None
    if not inventory:
        return dict(selected=False, off=dict(no_inventory=1))
    nodes = {n["name"] for n in inventory["nodes"]}
    assert len(nodes) == inventory["count"]
    stats = Counter(inventory=1, domain=len(nodes))
    for node in sorted(nodes):
        prior = descriptions(rows, ledger.namespace, "nodes", node) + descriptions(rows, ledger.namespace, "node", node)
        if prior:
            _, text = same_read(prior)
            if text is None:
                stats["conflict"] += 1
                continue
            origin = "reused"
        else:
            item = check("DescribeResource", {"resource_type":"nodes","name":node}, ref,
                "Same-node events show a transition to unschedulable.",
                "The current node state or event order contradicts that transition.")
            wire, _ = select_check([item], ledger, registry)
            if not wire:
                stats["inadmissible"] += 1
                continue
            with redirect_stdout(StringIO()):
                text = registry[wire["tool"]]._run(**wire["arguments"])
            origin = "extra"
        stats[origin] += 1
        status = node_history(text, node)["status"]
        stats["status_"+status] += 1
        if status == "toward_disabled":
            stats["positive_"+origin] += 1
    explanations = [dict(fault_object=obj,root_cause=mechanism) for obj, mechanism in sorted({
        (c.identity.partition("@")[2],CORDON) for c, info in ledger.evaluated
        if c.identity.partition("@")[0] == CORDON and info.get("candidate_source") == "observed"})]
    scopes = list(_scopes(ledger, ledger.evaluated))
    reason = ("no_bound_scope" if not scopes else
              "no_partial_cordon" if not any(set(blocks[CORDON]) and set(blocks[CORDON]) < domain
                                             for _,_,_,_,_,_,domain,blocks in scopes)
              else "other_scope_or_admission_limit")
    from asrs_bounded import graded_decide
    from asrs_snapshot import evaluate_snapshot_candidates
    direct = False
    for p in explanations:
        view = evaluate_snapshot_candidates(ledger,[p],ledger.component,ledger.rules,observable=True)
        c, info = view[0]
        gate = graded_decide(view, proposed=c.identity, format_valid=True, observable=True)
        if gate["decision"] == "accept" and all(c.conditions[k]=="supported" for k in "BML"):
            direct = True
    full = any(set(blocks[CORDON]) == domain and domain for _,_,_,_,_,_,domain,blocks in scopes)
    return dict(selected=False, off=stats, reason=reason, alternatives=explanations,
                full=full, direct=direct)


def main():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        restore(root,include=lambda p:p.name in {"model.jsonl","trace.json","result.json","plan.json",
                                                 "reviews.json","submission_reviews.json","review.jsonl"})
        prior = {tuple(r["case"]) for r in collect(root)}
    records = []
    for path in sorted((ROOT/"golden-trajectory/boutique/scheduling").glob("*/path1.json")):
        case = ("scheduling",path.parent.name)
        registry = build_tool_registry(create_k8s_tools(str(ROOT/"benchmark/boutique"/case[0]/case[1]),
                                       system="boutique",fault_category=case[0]))
        def capture(ledger):
            records.append(dict(case=case, overlap=case in prior, **compare(ledger,registry)))
        replay(json.loads(path.read_text())["diagnostic_trace"],registry,"boutique",True,observe=capture)
    assert len(records)==len({r["case"] for r in records})==164
    frozen = json.dumps(records,sort_keys=True).encode()
    print("GAP reference",sha256(frozen).hexdigest(),flush=True)
    from evaluation import load_ground_truth, prediction_scores
    groups = defaultdict(Counter)
    for row in json.loads(frozen):
        family, idx = row["case"]
        count = Counter(n=1, selected=int(row["selected"]))
        if row["selected"]:
            label = load_ground_truth(ROOT/"process-label/boutique"/family,idx)
            assert label["fault_object"] and label["root_cause"]
            matched = row["target"] and prediction_scores([row["target"]],label)["JRA"]
            count.update({k:row[k] for k in ("nodes","reads","all_bytes","one_bytes","other")})
            count[row["status"]] += 1
            count["same_target" if matched else "no_target_match"] += 1
            count["transition_match"] += int(bool(matched and row["transition"]))
            count["missing_target"] += int(not row["target"])
        else:
            count.update(row["off"])
            if row["off"].get("status_toward_disabled"):
                label = load_ground_truth(ROOT/"process-label/boutique"/family,idx)
                assert label["root_cause"] and label["fault_object"]
                hit = any(prediction_scores([p],label)["JRA"] for p in row["alternatives"])
                count["off_positive_cases"] += 1
                count["off_"+row["reason"]] += 1
                count["off_mechanism_match"] += label["root_cause"] == CORDON
                count["off_pair_available"] += hit
                count["off_full_domain"] += row["full"]
                count["off_direct_eligible"] += row["direct"]
        for group in ("total", "overlap" if row["overlap"] else "outside_pairs"):
            groups[group].update(count)
    for name, group in sorted(groups.items()):
        print("GAP reference",name,json.dumps(group,sort_keys=True))


if __name__ == "__main__":
    main()
