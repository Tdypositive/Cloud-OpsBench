"""Offline replay. Separate candidate generation, evidence delivery, and final submission."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys

from adapters import REPO, engine
from archive_review_pairs import collect, identity, observed_sets, panel, read, restore, verify
from asrs_bounded import graded_decide
from asrs_scheduling import CORDON
from asrs_snapshot import evaluate_snapshot_candidates
from cdea_node_history import opportunity, node_history
from cdea_online_state import OnlineLedger
from observation_helpers import action_key
from snapshot_read_plan import snapshot_read_plan


def candidate_view(ledger, draft):
    return evaluate_snapshot_candidates(ledger, draft, ledger.component, ledger.rules, observable=True)


def vector(c):
    return "".join(c.conditions[k].value[0] for k in "BMLX")


def flags(rows):
    return {c.identity: vector(c) for c, _ in rows}


def read_once(ledger, registry, wire):
    tool, args = wire["tool"], wire["arguments"]
    assert action_key(tool, args) not in ledger.attempted
    with redirect_stdout(StringIO()):
        raw = str(registry[tool]._run(**args))
    ref = min([0] + [e["step"] for e in ledger.entries]) - 1
    ledger.append(SimpleNamespace(step_id=ref, action_name=tool, action_input=args,
                                  observation=raw, error=None))
    return raw, ledger.entries[-1]


def plan(ledger, registry, draft):
    rows = candidate_view(ledger, draft)
    lead = rows[0][0].identity
    info, action = snapshot_read_plan(rows, lead, ledger, registry, ledger.attempted, None, "cdea",
        investigate_competitors=True, include_material_rivals=True, multi_candidate=True,
        include_semantic_sources=True, material_only=True)
    gate = graded_decide(rows, proposed=lead, format_valid=True, next_action=action,
                         competition=info.get("competition_gaps"), observable=True)
    return rows, gate, action


def scoped_hypothesis(rows, scope, mechanism):
    """A comparison target only. Never promote an alternative to a verified explanation."""
    hits = set()
    if not scope:
        return None
    for c, info in rows:
        cause, _, obj = c.identity.partition("@")
        if (info.get("candidate_source") == "observed" and c.scope == "snapshot"
                and info.get("competition_scope_key") == scope and cause == mechanism
                and all(c.conditions[k] == "supported" for k in "BM")
                and c.conditions["L"] not in {"refuted", "conflict"}
                and c.conditions["X"] != "conflict"):
            hits.add((obj, cause))
    if len(hits) != 1:
        return None
    obj, cause = hits.pop()
    return dict(fault_object=obj, root_cause=cause)


def comparison_list(draft, hypothesis, status, visible):
    # Analysis-only view. The original draft and its ranks remain immutable.
    if (not hypothesis or status != "toward_disabled" or not visible
            or any(identity(x) == identity(hypothesis) for x in draft)):
        return list(draft)
    return [*draft, dict(hypothesis, rank=len(draft)+1)]


def packet_view(ledger, question, draft):
    from numbered_review import ReviewPacket
    packet = ReviewPacket.from_draft(ledger, {"top_3_predictions": draft})
    prompt = packet.prompt(question, [])
    body = json.loads(prompt.rsplit("\n", 1)[-1])
    assert list(map(identity, body["candidates"])) == list(map(identity, draft))
    return body, len(prompt.encode())


def visible_history(body, ref, node):
    # Use only contiguous, offset-checked evidence included in the reviewer input.
    items = [e for e in body["observations"] if e["step"] == ref]
    if len(items) != 1:
        return False
    item, = items
    if (item["status"] != "observed" or item["tool"] != "DescribeResource"
            or item["arguments"].get("name") != node):
        return False
    raw = ""
    for span in item["spans"]:
        if span["id"] != f"E{ref}.{len(raw)}":
            return False
        raw += span["text"]
    return node_history(raw, node)["status"] == "toward_disabled"


def probe(ledger, registry, question, draft):
    offer = opportunity(ledger, registry)
    if not offer:
        return dict(status="not_offered")
    target = scoped_hypothesis(ledger.evaluated, offer["scope"], CORDON)
    _, before = packet_view(ledger, question, draft)
    raw, entry = read_once(ledger, registry, offer["wire"])
    status = node_history(raw, offer["node"])["status"] if entry["status"] == "observed" else "unavailable"
    body, after = packet_view(ledger, question, draft)
    visible = visible_history(body, entry["step"], offer["node"])
    assert not visible or status == "toward_disabled"
    current = scoped_hypothesis(ledger.evaluated, offer["scope"], CORDON)
    if current != target or ledger.state.get("conflicts") or ledger.state.get("conflicting_pods"):
        target = None
    view = comparison_list(draft, target, status, visible)
    extra, expanded = packet_view(ledger, question, view)
    assert body["observations"] == extra["observations"]
    return dict(status=status, visible=visible, target=target, added=len(view)>len(draft),
                read_bytes=after-before, candidate_bytes=expanded-after,
                template=offer["template_used"])


def replay(root, record, rt, rules):
    from tools.cloudops import build_tool_registry, create_k8s_tools
    case, draft = record["case"], record["draft"]
    trace = read(root/record["path"])
    ledger = OnlineLedger(trace["metadata"]["namespace"], rt.component, rules)
    for step in trace["steps"][:record["n"]-1]:
        if step["action_type"] == "tool":
            ledger.append(SimpleNamespace(**step))
    observed = candidate_view(ledger, [])
    assert flags(observed) == {p["root_cause"]+"@"+p["fault_object"]:
                               "".join(s[0] for s in p["flags"]) for p in record["observed"]}
    initial = {c.identity: sorted({q["arguments"].get("resource_type",q["tool"])
               for q in info.get("next_checks",[])}) for c, info in observed}
    registry = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                                    system="boutique", fault_category=case[0]))
    rows, gate, action = plan(ledger, registry, draft)
    reads = []
    while action and gate["decision"] == "continue":
        _, entry = read_once(ledger, registry, action)
        rows, gate, action = plan(ledger, registry, draft)
        reads.append(dict(kind=entry["args"].get("resource_type", entry["tool"]),
                          status=entry["status"], flags=flags(rows)))
    before = flags(rows)
    trial = probe(ledger, registry, trace["question"], draft) if gate["decision"] != "accept" else dict(status="already_accepted")
    after = flags(candidate_view(ledger,draft))
    offered = {c.identity:[a["arguments"].get("resource_type",a["tool"]) for a in info.get("next_checks", [])]
               for c,info in rows if info.get("next_checks")}
    return dict(case=case, draft=draft, path=record["path"], initial=initial, reads=reads,
                terminal=gate["terminal_status"], flags=before, after=after, trial=trial, pending=offered)

def score(root, frozen):
    sys.path.insert(0,str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    groups = defaultdict(Counter)
    cases = defaultdict(set)
    for item in json.loads(frozen):
        case = tuple(item["case"])
        assert verify(root/item["path"],case) == "exact_receipt"
        label = load_ground_truth(REPO/"process-label/boutique"/case[0], case[1])
        truth = label["root_cause"]+"@"+label["fault_object"]
        draft = item["draft"]
        def hit(x):
            return bool(prediction_scores([x],label)["JRA"])
        right = hit(draft[0])
        covered = any(map(hit,draft))
        present = truth in item["initial"]
        group = "right" if right else ("wrong_present" if present else "wrong_absent")
        trial, reads = item["trial"], item["reads"]
        count = Counter(n=1, reads=len(reads), covered=int(covered))
        count[item["terminal"]] += 1
        count["probe_"+trial["status"]] += 1
        count["flags_"+item["flags"].get(truth,"absent")] += 1
        count["flags_changed"] += item["flags"] != item["after"]
        if present:
            count["wants_"+"+".join(item["initial"][truth])] += 1
            if reads:
                count["first_"+reads[0]["kind"]+"_"+reads[0]["status"]] += 1
                count["after_first_"+reads[0]["flags"].get(truth,"absent")] += 1
            if truth in item["pending"]:
                count["pending_"+"+".join(item["pending"][truth])] += 1
        tags = ["all",group]
        if "visible" in trial:
            tags.append("opportunity")
            count["extra_reads"] += 1
            count["extra_bytes"] += trial["read_bytes"]
            count["candidate_bytes"] += trial["candidate_bytes"]
            if trial["visible"]:
                tags.append("transition")
                count["visible"] += 1
                if trial["target"]:
                    count["target_hit"] += hit(trial["target"])
                    count["target_wrong"] += not hit(trial["target"])
                if trial["added"]:
                    count["added"] += 1
                    count["new_hit"] += hit(trial["target"]) and not covered
                    count["added_wrong"] += not hit(trial["target"])
        for name in tags:
            groups[name].update(count)
            cases[name].add(case)
    for name in sorted(groups):
        print("GAP",name,len(cases[name]),json.dumps(groups[name],sort_keys=True))


def main():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        restore(root, include=lambda p:p.name in {"model.jsonl","trace.json","result.json","plan.json",
                                                  "reviews.json","submission_reviews.json","review.jsonl"})
        rows = collect(root)
        current = panel(root)
        observed_sets(root,rows)
        base = json.dumps(dict(historical=rows, panel=current),sort_keys=True).encode()
        assert sha256(base).hexdigest() == "5c5934fa6a06a5dba700ce76df2b36ea5cd87d608016eb77189e35eb3563be63"
        with engine(REPO) as rt:
            rules = rt.component.load_rules()
            result = [replay(root, row, rt, rules) for row in rows]
        frozen = json.dumps(result,sort_keys=True).encode()
        print("GAP frozen",sha256(frozen).hexdigest(), flush=True)
        score(root,frozen)


if __name__ == "__main__":
    main()
