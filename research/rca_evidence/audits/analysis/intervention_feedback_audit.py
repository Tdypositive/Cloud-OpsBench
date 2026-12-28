"""Offline instrumentation of fixed-prefix replay; no labels or model calls.

Run from the checkout: python research/rca_evidence/audits/intervention_feedback_audit.py
Outputs JSONL. Receipt effects are tracked state changes, not causal benefit.
"""
import json
from unittest.mock import patch
import replay_link_context as rc


def audit(rows, registry, namespace):
    frames = []
    original = rc.run_ordinary_acquisition

    def capture(engine, history, remaining, decision):
        ledger = engine.ledger
        before = {a["ref"] for a in ledger.actions}
        native = next((a for a in ledger.actions if a["ref"] == history[-1].step_id), None)
        result = original(engine, history, remaining, decision)
        added = [a for a in ledger.actions if a["ref"] not in before]
        entries = {e["step"]: e for e in ledger.entries}
        dispatched = {r["read"]["receipt"]["step"]: r for r in engine.records
                      if (r.get("read") or {}).get("receipt")}
        def basis(ref):
            r = dispatched.get(ref, {})
            return dict(refs=(r.get("selected_basis") or {}).get("basis_refs", []),
                        trigger=r.get("trigger"), contract=r.get("observation_contract"))
        frames.append(dict(prefix=history[-1].step_id, decision=decision,
                           native_effect=native["effect"] if native else None,
                           automatic=[dict(ref=a["ref"], tool=entries[a["ref"]]["tool"],
                                           args=entries[a["ref"]]["args"], basis=basis(a["ref"]), effect=a["effect"],
                                           delta=a.get("delta", {})) for a in added if a["ref"] < 0]))
        return result

    with patch.object(rc, "run_ordinary_acquisition", capture):
        replay = rc.replay(rows, registry, namespace, True)
    assert len(frames) == len(replay["frames"])
    for frame, rendered in zip(frames, replay["frames"]):
        assert frame["prefix"] == rendered["prefix"]
        frame["displayed_refs"] = rendered["displayed_refs"]
        frame["visible_candidates"] = rendered["visible_candidates"]
    return frames


def main():
    for family in ("service", "runtime", "scheduling", "performance"):
        root = rc.ROOT / "golden-trajectory/boutique" / family
        for path in sorted(root.glob("*/path1.json")):
            directory = rc.ROOT / "benchmark/boutique" / family / path.parent.name
            registry = rc.build_tool_registry(rc.create_k8s_tools(str(directory), system="boutique",
                                                                  fault_category=family))
            rows = json.loads(path.read_bytes())["diagnostic_trace"]
            print(json.dumps(dict(case=family + "/" + path.parent.name,
                                  frames=audit(rows, registry, "boutique")), sort_keys=True))


if __name__ == "__main__":
    main()
