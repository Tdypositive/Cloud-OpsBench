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
from asrs_scheduling import check, CORDON
from review_candidate_gap import scoped_hypothesis


def compare(ledger, registry):
    chosen = opportunity(ledger, registry)
    if not chosen:
        return dict(selected=False)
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
        for group in ("total", "overlap" if row["overlap"] else "outside_pairs"):
            groups[group].update(count)
    for name, group in sorted(groups.items()):
        print("GAP reference",name,json.dumps(group,sort_keys=True))


if __name__ == "__main__":
    main()
