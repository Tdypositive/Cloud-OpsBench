"""Compare two checkouts on fixed observations, without labels or model calls.

Each proposed identity is hypothetical. Execute a selected cluster read on a
private copy of the same prefix, then evaluate again. Do not count alternative
drafts from a single trajectory as independent real-world tool savings.
"""
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import selective_intervention as si
from asrs_runtime_plan import execute_planned_read
from native_stop_recovery import reachability

rc = si.rc
TOOL = "GetClusterConfiguration"


def decide(ledger, registry, identity):
    selected = []
    original = si.snapshot_read_plan

    def capture(*args, **kwargs):
        plan, wire = original(*args, **kwargs)
        selected.append((args[0], plan, wire))
        return plan, wire

    with patch.object(si, "snapshot_read_plan", capture):
        move = si.transition(ledger, registry, identity)
    (rows, plan, wire), = selected
    flags = {c.identity: c.conditions for c, _ in rows}
    gate = si.graded_decide(rows, proposed=identity, format_valid=True, observable=True,
                            next_action=wire, competition=plan.get("competition_gaps"))
    state = dict(decision=move, conditions=flags, wire=wire)
    if any(d.get("defer_inventory_basis") is not None for _, d in rows):
        state["recovery"] = reachability(rows, identity, ledger, registry, gate)["state"]
    return state


def follow(ledger, registry, h, before):
    copy = rc.OnlineLedger(ledger.namespace)
    for e in ledger.entries:
        copy.append(rc.record(e["step"], e["tool"], e["args"], ledger.raw(e["step"]), e.get("error")))
        if e["step"] > 0:
            copy.update_semantics([])
    assert decide(copy, registry, h) == before

    def dispatch(tool, args):
        with redirect_stdout(StringIO()):
            raw = registry[tool]._run(**args)
        return dict(observation=raw if isinstance(raw, str) else json.dumps(raw), error=None)

    tools = rc.ChargedNativeTools(SimpleNamespace(execute=dispatch), 1)
    result = execute_planned_read(copy, tools, before["wire"], append=rc.append)
    assert tools.calls == 1 and result["status"] == "read"
    assert result["receipt"]["status"] == "observed"
    return dict(chars=len(copy.raw(result["receipt"]["step"])), after=decide(copy, registry, h))


def freeze():
    for family in ("service", "runtime", "scheduling", "performance"):
        root = rc.ROOT / "golden-trajectory/boutique" / family
        for path in sorted(root.glob("*/path1.json")):
            directory = rc.ROOT / "benchmark/boutique" / family / path.parent.name
            registry = rc.build_tool_registry(rc.create_k8s_tools(str(directory), system="boutique",
                                                                  fault_category=family))
            probes = {}

            def inspect(ledger):
                for h in si.probe(ledger):
                    first = decide(ledger, registry, h)
                    item = dict(first=first)
                    if first["decision"]["move"] == "read" and first["decision"]["tool"] == TOOL:
                        item.update(follow(ledger, registry, h, first))
                    probes[h] = item

            trace = rc.replay(json.loads(path.read_bytes())["diagnostic_trace"], registry,
                              "boutique", True, observe=inspect)
            print(json.dumps(dict(case=family + "/" + path.parent.name, probes=probes,
                                  trace=trace), sort_keys=True))


def load(path):
    raw = Path(path).read_bytes()
    print("FROZEN", sha256(raw).hexdigest())
    rows = [json.loads(line) for line in raw.splitlines()]
    assert len(rows) == len({r["case"] for r in rows})
    return {r["case"]:r for r in rows}


def compare(a, b):
    assert a.keys() == b.keys()
    counts = Counter(cases=len(a))
    for case, left in a.items():
        right = b[case]
        assert left["trace"] == right["trace"], case
        assert left["probes"].keys() == right["probes"].keys()
        lengths = set()
        for h, old in left["probes"].items():
            counts["proposals"] += 1
            new = right["probes"][h]
            if old == new:
                if "after" in old:
                    counts["retained_inventory_probes"] += 1
                    counts["retained_with_condition_change"] += (
                        old["first"]["conditions"] != old["after"]["conditions"])
                    counts["retained_to_" + old["after"]["decision"]["move"]] += 1
                continue
            assert old["first"]["wire"] == dict(tool=TOOL, arguments={})
            assert old["first"]["conditions"] == old["after"]["conditions"] == new["first"]["conditions"]
            assert old["after"]["decision"] == new["first"]["decision"]
            assert new["first"]["decision"]["move"] == "abstain" and new["first"]["wire"] is None
            assert old["first"]["recovery"] == "reachable"
            assert new["first"]["recovery"] == "declared_native_path_limit"
            counts["removed_draft_reads"] += 1
            lengths.add(old["chars"])
        if lengths:
            assert len(lengths) == 1
            counts["affected_cases"] += 1
            counts["one_read_per_case_chars"] += lengths.pop()
    return counts


if __name__ == "__main__":
    if len(sys.argv) == 1:
        freeze()
    else:
        totals = compare(load(sys.argv[1]), load(sys.argv[2]))
        print("DEFERRED", json.dumps(totals, sort_keys=True))
        assert totals["cases"] == 292 and totals["affected_cases"] > 0
