"""Measure a single shared B prerequisite on an isolated ledger at each eligible scope."""
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json

import selection_dispatch as dispatch
from binding_path import shadow
from native_cdea_acquisition import observed_identity, new_native_receipt
from question_routing import engine, REPO, restore, histories, locate


def main():
    counters, checks, baseline = Counter(), Counter(), defaultdict(Counter)
    cases = set()
    with TemporaryDirectory() as folder, engine(REPO) as rt:
        from tools.cloudops import build_tool_registry, create_k8s_tools
        root = Path(folder)
        restore(root, include=lambda p:p.name in {"trace.json","model.jsonl","plan.json"})
        rules = rt.component.load_rules()
        ordinary = dispatch.run_ordinary_acquisition
        for path, ns, steps in histories(root, Counter(), include_path=True):
            case = locate(path)
            if not case:
                continue
            counters["traces"] += 1
            registry = build_tool_registry(create_k8s_tools(
                str(REPO/"benchmark/boutique"/case[0]/case[1]), system="boutique", fault_category=case[0]))
            seen, outcomes = set(), {}

            def probe(agent, history, remaining, decision):
                ledger = agent.ledger
                previous = len(ledger.entries)
                result = ordinary(agent, history, remaining, decision)
                if len(ledger.entries) != previous or decision["mode"] == "yield":
                    return result
                latest = ledger.entries[-1]
                app = latest["args"].get("app_name")
                if not app or latest["step"] != history[-1].step_id:
                    return result
                row = dict(progress=[], ordinary=True, offered=set(), tested=[])
                shadow(agent, row, seen, checks)
                if row["tested"]:
                    identity = observed_identity(latest,registry,ns)
                    prior = [e for e in ledger.entries[:-1] if identity is not None
                             and observed_identity(e,registry,ns) == identity]
                    assert new_native_receipt(ledger,registry) == (identity is not None and not prior)
                    if identity is None:
                        counters["invalid_identity"] += 1
                    elif not prior:
                        counters["new_receipt"] += 1
                    else:
                        source = "automatic" if prior[0]["step"] < 0 else "native"
                        counters["repeat_from_"+source] += 1
                        counters["identical_raw_arguments"] += prior[0]["args"] == latest["args"]
                        counters["identical_raw_response"] += (
                            ledger.raw(prior[0]["step"]) == ledger.raw(latest["step"]))
                    obj = "app/"+app
                    info = outcomes.setdefault(obj,dict(success=False, sources=set(), at=len(ledger.entries)))
                    info["success"] |= any(ok for _,ok in row["tested"])
                    info["sources"].update(t for t,_ in row["tested"])
                    counters["trigger_"+latest["tool"]] += 1
                    if row["listing"][0] and not row["listing"][1]:
                        counters["all_source_offers_deferred"] += 1
                    info["ledger"] = ledger
                return result

            with patch.object(dispatch, "run_ordinary_acquisition",probe):
                _, final = dispatch.replay(ns, steps, registry, rt, rules, baseline, "on")
            if outcomes:
                counters["affected_traces"] += 1
                cases.add(case)
            for obj, info in outcomes.items():
                counters["objects"] += 1
                counters["any_support"] += info["success"]
                later = [v["B"] for h,v in final.items() if h.split("@",1)[1] == obj]
                counters["absent_at_end"] += not later
                counters["already_supported_at_end"] += "supported" in later
                counters["supported_in_probe_unknown_at_end"] += (
                    info["success"] and bool(later) and set(later)=={"unknown"})
                entries = info["ledger"].entries[info["at"]:]
                counters["later_native_same_object_manifest"] += any(
                    e["step"] > 0 and e["tool"] == "GetAppYAML" and
                    e["args"].get("app_name") == obj[4:] for e in entries)
        counters["affected_cases"] = len(cases)
        assert counters["traces"] == 107
        assert baseline["on"]["prefixes"] == 542 and baseline["on"]["reads"] == 213
        print("CHECK cohort",json.dumps(counters,sort_keys=True))
        print("CHECK alternatives",json.dumps(checks,sort_keys=True))


if __name__ == "__main__":
    main()
