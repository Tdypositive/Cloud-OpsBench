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
from performance_code_scope import ledger_source_scope


def display_values(raw, tool, namespace, app):
    """Audit only. Compare declarations by container name, field and units."""
    from asrs_scheduling import quantity
    from evidence_ledger import deployment_manifest
    result = {}
    if tool == "GetAppYAML":
        spec = deployment_manifest(raw, namespace, app) or {}
        containers = spec.get("template", {}).get("spec", {}).get("containers", [])
        for c in containers:
            for group in ("requests", "limits"):
                for dim in ("cpu", "memory"):
                    value = c.get("resources", {}).get(group, {}).get(dim)
                    if value is not None:
                        result[c["name"], group, dim] = quantity(str(value), dim)
    if tool == "DescribeResource":
        inside = False
        name = group = None
        for line in raw.splitlines():
            if line == "  Containers:":
                inside = True
                continue
            if not inside:
                continue
            if line.strip() and not line.startswith("   "):
                break
            if m := re.fullmatch(r"   ([a-z0-9.-]+):", line):
                name, group = m[1], None
            elif line.startswith("    ") and not line.startswith("     "):
                group = line.strip().lower().rstrip(":")
            elif name and group in ("limits","requests"):
                if m := re.fullmatch(r"      (cpu|memory):\s+(\S+)\s*", line):
                    result[name, group, m[1]] = quantity(m[2], m[1])
    return result


def followup(acq, ledger, tools, app, enabled):
    """Fix the next native action to the same observed app in both arms."""
    args = {"service_name":app}
    response = tools.execute("GetServiceDependencies", args)
    ledger.append(SimpleNamespace(step_id=2, action_name="GetServiceDependencies",
        action_input=args, observation=response["observation"], error=response.get("error")))
    topology = ledger.entries[-1]
    with contrast_mode(enabled):
        read = acq.advance(7)
        acq.complete_comparison_batch(read, 7)
        acq.complete_resource_comparison(read, 7)
        acq.complete_effect_context(7)
    automatic = [e for e in ledger.entries if e["step"] < 0]
    return dict(topology=topology["observation_sha256"], status=topology["status"],
                reads=len(automatic), chars=sum(len(ledger.raw(e["step"]) or "") for e in automatic),
                complete=ledger_source_scope(ledger, app)["status"] == "all_listed_sources_observed",
                sources=sorted(e["observation_sha256"] for e in automatic if e["tool"] == "GetSourceCode"
                               and e["status"] == "observed"))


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
    first_calls = tools.calls - 1
    second = None
    if app and binding == "supported" and tool in ("DescribeResource", "GetAppYAML"):
        second = followup(acq, ledger, tools, app, enabled)
    return dict(metrics=display_values(raw, tool, system, app), second=second, initial=ledger.entries[0]["observation_sha256"], pool=decision.get("pool", []),
                selected=decision.get("selected"), tool=tool, app=app, binding=binding,
                status=receipt.get("status"), chars=len(raw), markers=markers, calls=first_calls,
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
            stats["equal_displayed_configuration"] += int(bool(new["metrics"]) and
                None not in new["metrics"].values() and old["metrics"] == new["metrics"])
            a, b = old["second"], new["second"]
            if a and b:
                assert a["topology"] == b["topology"] and a["status"] == b["status"]
                stats["followup_paired"] += 1
                stats["followup_observed"] += int(a["status"] == "observed")
                stats["same_complete_sources"] += int(a["complete"] and b["complete"] and
                                                       bool(a["sources"]) and a["sources"] == b["sources"])
                for arm, item in [("before", a), ("after", b)]:
                    stats[arm + "_total_auto_reads"] += item["reads"]
                    stats[arm + "_total_auto_chars"] += item["chars"]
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
