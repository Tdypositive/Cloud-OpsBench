"""Fixed historical observations and drafts. No model, scores, labels or live tools."""
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from adapters import REPO, RESEARCH, engine
from ledger import restore


class Tracked(dict):
    def __init__(self, entries):
        super().__init__(entries)
        self.lookups = Counter()

    def __getitem__(self, key):
        self.lookups[key] += 1
        return super().__getitem__(key)


def load_probe(component, tmp):
    original = component.load_rules()
    source = json.loads(component.KNOWLEDGE.read_text())
    rows = source["rules"]
    ids = {r["id"] for r in rows}
    assert len(rows) == len(ids) and set(original) <= ids
    path = tmp / "variant.json"
    required = set()
    with patch.object(component, "KNOWLEDGE", path):
        for row in rows:
            path.write_text(json.dumps(dict(source, rules=[r for r in rows if r != row])))
            try:
                other = component.load_rules()
            except KeyError as exc:
                assert exc.args == (row["id"],)
                required.add(row["id"])
            else:
                assert other == original
    assert required == set(original)
    print("LOAD", json.dumps(dict(indexed=len(ids), required=sorted(required),
          identical_without_one=len(ids)-len(required))))
    return original, ids


def histories(root, counts, *, include_path=False):
    seen = set()
    for path in sorted(root.rglob("trace.json")):
        journal = path.with_name("model.jsonl")
        if not journal.exists():
            continue
        counts["paired_files"] += 1
        trace = json.loads(path.read_text())
        steps = trace.get("steps", [])
        replies = [json.loads(s) for s in journal.read_text().splitlines()]
        if (trace.get("system_name") != "boutique" or trace.get("local_fixture")
                or not steps or len(replies) != len(steps)
                or not all(r.get("status") == "received" and r.get("response_id")
                           and r.get("usage") and r.get("text") == s.get("raw_model_output")
                           for r,s in zip(replies,steps))):
            continue
        counts["aligned"] += 1
        key = tuple(r["response_id"] for r in replies)
        if key in seen:
            continue
        seen.add(key)
        counts["traces"] += 1
        item = (trace["metadata"]["namespace"], steps)
        yield (path, *item) if include_path else item


def replay(component, rules, ns, steps, registry, counts, catalog, *, observe_gate=None):
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot_candidates
    from advisor_plan import candidate_choices
    from cdea import advice_decision
    from snapshot_read_plan import snapshot_read_plan
    from asrs_bounded import graded_decide
    ledger = EvidenceLedger(ns)
    outputs = []
    for step in steps:
        kind = step["action_type"]
        if kind == "tool":
            ledger.append(SimpleNamespace(**step))
            draft = []
        elif kind == "submit":
            draft = step["action_input"]["top_3_predictions"]
            if not draft:
                continue
        else:
            continue
        rows = evaluate_snapshot_candidates(ledger, draft, component, rules, observable=True)
        for candidate, detail in rows:
            cause = candidate.identity.split("@")[0]
            if cause in catalog:
                counts.add((cause,detail["validator"]))
        status = [(c.identity, c.conditions) for c,_ in rows]
        if not draft:
            pool = candidate_choices(rows,ledger,registry,None)
            selected = advice_decision(pool[0],pool[1],None)["selected"] if pool else None
            outputs.append((kind, selected, None, status))
        else:
            top = rows[0][0].identity
            plan, action = snapshot_read_plan(rows,top,ledger,registry,ledger.attempted,None,"cdea",
                investigate_competitors=True, include_material_rivals=True, multi_candidate=True,
                include_semantic_sources=True, material_only=True)
            gate = graded_decide(rows,proposed=top,format_valid=True,next_action=action,
                                 competition=plan.get("competition_gaps"),observable=True)
            if observe_gate is not None:
                observe_gate(rows, top, action, gate)
            outputs.append((kind, action, gate["decision"], status))
    return outputs


def positive_control(component, rules):
    """A real change of the B verdict on a constructed receipt, outside history."""
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot
    for cause, rule in rules.items():
        ledger = EvidenceLedger("lab")
        unit = rule.component
        ledger.append(SimpleNamespace(step_id=1,action_name="CheckNodeServiceStatus",
            action_input=dict(node_name="test-node",service_name=unit),error=None,
            observation=f"Service: {unit}\nNode: test-node\nStatus: {unit}.service\n  Active: failed"))
        proposal = dict(root_cause=cause,fault_object="node/test-node")
        result = [evaluate_snapshot(ledger,proposal,component,policy,observable=True)[0]
                  for policy in (rules,{})]
        assert [c.conditions["B"] for c in result] == ["supported","unknown"]
        print("CONTROL",cause,"binding_changed")


def main():
    opened = Counter()
    def track(event, args):
        if event == "open" and isinstance(args[0], str):
            name = Path(args[0]).name
            if name in ("tool_capabilities.json", "evidence_rules.json"):
                opened[name] += 1
    sys.addaudithook(track)
    with TemporaryDirectory() as folder, engine(REPO) as rt:
        from tools.cloudops import create_k8s_tools, build_tool_registry
        tmp = Path(folder)
        rules, ids = load_probe(rt.component,tmp)
        # Use the default tool schemas only. Never execute selected actions.
        (tmp/"tool_cache.json").write_text("{}")
        registry = build_tool_registry(create_k8s_tools(str(tmp),system="boutique"))
        archive = tmp/"archive"
        restore(archive,include=lambda p:p.name in {"trace.json","model.jsonl"})
        from decision_boundary_audit import CATALOG
        startup = opened.copy()
        counts = Counter()
        used = set()
        tracked = Tracked(rules)
        for ns, steps in histories(archive,counts):
            before = sum(tracked.lookups.values())
            full = replay(rt.component,tracked,ns,steps,registry,used,ids)
            empty = replay(rt.component,{},ns,steps,registry,set(),ids)
            counts["lookup_traces"] += sum(tracked.lookups.values()) > before
            for a,b in zip(full,empty,strict=True):
                kind = a[0]
                counts[kind] += 1
                counts[kind+"_planned"] += a[1] is not None
                for i,key in enumerate(("action","gate","conditions"),1):
                    counts[kind+"_changed_"+key] += a[i] != b[i]
        assert counts["traces"] and counts["submit"] and counts["tool"]
        for key in sorted(ids):
            print("RULE",json.dumps(dict(id=key,component=key in rules,python=key in CATALOG,
                lookups=tracked.lookups.get(key,0),validators=sorted(v for k,v in used if k==key))))
        print("TOTAL",json.dumps(dict(counts=counts,lookups=tracked.lookups,
              replay_opens=opened-startup,python_overlap=len(ids & CATALOG),
              tool_catalog_opens=opened["tool_capabilities.json"],
              matched=len({k for k,v in used}),routed=len({k for k,v in used if v!="uncovered"}),
              uncovered=sorted(k for k,v in used if v=="uncovered")),sort_keys=True))


        positive_control(rt.component,rules)


if __name__ == "__main__":
    main()
