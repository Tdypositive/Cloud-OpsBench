"""Paired offline comparison at fixed native prefixes. No model or scorer."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from adapters import engine
from archive_review_pairs import collect, read, restore
from cdea_gap_guidance import advance as guide
from cdea_quiet_placement import PlacementLedger, advance as quiet
from native_baseline import ROOT
from native_cdea_acquisition import NativeCDEA
from native_treatment import ChargedNativeTools


def compare(root, rows):
    result = Counter()
    unique = defaultdict(set)
    with engine(ROOT) as rt:
        from runtime.core import ToolExecutor
        from tools.cloudops import create_k8s_tools, build_tool_registry
        rules = rt.component.load_rules()
        for rec in rows:
            case = "boutique/" + "/".join(rec["case"])
            trace = read(root/rec["path"])
            registry = build_tool_registry(create_k8s_tools(str(ROOT/"benchmark"/case),
                                           system="boutique", fault_category=rec["case"][0]))
            def make():
                ledger = PlacementLedger(trace["metadata"]["namespace"], rt.component, rules)
                return NativeCDEA(ledger, ChargedNativeTools(ToolExecutor(registry), 40), registry, rt.component, rules)
            new, old = make(), make()
            for raw in trace["steps"][:rec["n"]]:
                if raw.get("action_type") != "tool":
                    continue
                step = NS(**raw)
                new.ledger.append(step)
                guide(new, [step])
                kind = new.records[-1]["reason"]
                old.ledger.append(step)
                before = old.tools.calls
                shown = bool(quiet(old, [step], 40))
                assert not new.tools.calls
                if old.tools.calls > before:
                    group = kind + ("_old_shown" if shown else "_old_silent")
                    result[group] += 1
                    unique[group].add(case)
                    result["old_reads"] += old.tools.calls - before
            result["traces"] += 1
    result["unique_cases"] = len({r["case"] for r in rows})
    for group, cases in unique.items():
        result[group + "_cases"] = len(cases)
    return result


def main():
    if not __debug__:
        raise RuntimeError("Offline checks require assertions")
    with TemporaryDirectory() as temp, redirect_stdout(StringIO()):
        root = Path(temp)
        restore(root, include=lambda p: p.name in {"model.jsonl", "trace.json", "result.json",
                "plan.json", "reviews.json", "submission_reviews.json", "review.jsonl"})
        rows = collect(root)
        assert len(rows) == 61
        counts = compare(root, rows)
    print(json.dumps(counts, sort_keys=True))


if __name__ == "__main__":
    main()
