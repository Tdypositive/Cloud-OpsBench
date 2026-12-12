"""Paired, provider-free, first-action replay. No labels or model calls.

Start with one actual GetAlerts per arm. Rebuild the same registered
pool, then compare the actions and their independently observed returns.
"""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "research/rca_evidence/runtime"))
from native_treatment import ChargedNativeTools, native_module, engine
from evidence_ledger import EvidenceLedger
from native_cdea_acquisition import NativeCDEA
from cdea_contrast import contrast_mode
from cdea_comparison_inputs import resource_configuration
from asrs_code_defect import app_binding


def run(path, native, component, rules, enabled):
    system = path.parents[1].name
    registry = native.build_tool_registry(native.create_k8s_tools(
        str(path), system=native.TOOL_SYSTEM[system], fault_category=path.parent.name))
    tools = ChargedNativeTools(native.ToolExecutor(registry), 40)
    ledger = EvidenceLedger(system)
    alert = tools.execute("GetAlerts", {})
    assert not alert.get("error")
    ledger.append(SimpleNamespace(step_id=1, action_name="GetAlerts", action_input={},
                                  observation=alert["observation"], error=None))
    acq = NativeCDEA(ledger, tools, registry, component, rules)
    with contrast_mode(enabled):
        read = acq.advance(8)
    row = acq.records[0] if acq.records else {}
    decision = row.get("decision", {})
    receipt = (read or {}).get("receipt", {})
    tool = receipt.get("tool")
    args = receipt.get("args", {})
    app = args.get("app_name") or args.get("name")
    raw = ledger.raw(receipt["step"]) if receipt else ""
    binding = app_binding(ledger, app)[0].verdict.value if app else None
    # Textual markers in descriptions are also reported to avoid mistaking
    # parser availability for exclusive access to configuration information.
    markers = bool(re.search(r"(?im)^\s*(?:cpu|memory)\s*:\s*\S", raw))
    return dict(initial=ledger.entries[0]["observation_sha256"], pool=decision.get("pool", []),
                selected=decision.get("selected"), tool=tool, app=app, binding=binding,
                status=receipt.get("status"), chars=len(raw), markers=markers, calls=tools.calls-1,
                structured=bool(tool == "GetAppYAML" and resource_configuration(raw, system, app)),
                preference=decision.get("contrast_priority"), realized=row.get("contrast_return"))


def main():
    paths = sorted((ROOT / "benchmark/boutique/performance").glob("*/tool_cache.json"))
    assert paths
    stats = Counter()
    with engine(ROOT) as runtime:
        native = native_module(ROOT)
        component = runtime.component
        rules = component.load_rules()
        for path in paths:
            with redirect_stdout(StringIO()):
                old, new = [run(path.parent, native, component, rules, mode) for mode in [False, True]]
            assert old["initial"] == new["initial"] and old["pool"] == new["pool"]
            stats["paired"] += 1
            if old["selected"] == new["selected"]:
                assert (old["tool"],old["calls"]) == (new["tool"],new["calls"])
                continue
            pref = new["preference"]
            assert pref and pref["changed"] and pref["previous"] == old["selected"]
            assert pref["selected"] == new["selected"] and new["realized"]
            assert old["app"] == new["app"] and old["calls"] == new["calls"] == 1
            stats["changed"] += 1
            for arm, row in [("before",old), ("after",new)]:
                stats[arm + "_bound"] += int(row["binding"] == "supported")
                stats[arm + "_observed"] += int(row["status"] == "observed")
                stats[arm + "_resource_text"] += int(row["markers"])
                stats[arm + "_structured_config"] += int(row["structured"])
                stats[arm + "_chars"] += row["chars"]
            stats["actual_dimension_matched"] += int(bool(new["realized"].get("projected_dimensions")))
    print("Same-prefix comparisons. Return statistics cover changed choices only.")
    print(json.dumps(dict(stats), sort_keys=True))
    assert stats["changed"] > 0


if __name__ == "__main__":
    main()
