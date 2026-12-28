"""Freeze observations and decisions before reading offline evaluation labels."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from entry_log_replay import ROOT, trial, json, graded_decide, evaluate_snapshot_candidates
from replay_link_context import OnlineLedger, native_step, create_k8s_tools, build_tool_registry
from asrs_performance import alert_rows
from cdea_resource_contrast import resource_contrasts
from tools.cloudops import SYSTEM_CONFIG


def freeze(ledger, identities):
    decisions = {}
    for h in sorted(identities):
        cause, target = h.split("@", 1)
        proposals = [dict(root_cause=cause, fault_object=target)]
        evaluated = evaluate_snapshot_candidates(ledger, proposals, None, {}, observable=True)
        c, = [c for c,_ in evaluated if c.identity == h]
        gate = graded_decide(evaluated, proposed=h, format_valid=True, observable=True)
        decisions[h] = (c.conditions, gate["decision"], gate.get("terminal_status"))
    return decisions


def measure(path):
    replay = trial(path, False)
    bare = OnlineLedger("boutique")
    for i, row in enumerate(json.loads(path.read_text())["diagnostic_trace"], 1):
        bare.append(native_step(i, row))
        bare.update_semantics([])
    ids = set(replay["verdicts"])
    return (freeze(bare, ids), freeze(replay["ledger"], ids),
            resource_contrasts(replay["ledger"]), len(replay["reads"]))


def coverage():
    groups = {}
    for system in SYSTEM_CONFIG:
        for cache in (ROOT/"benchmark"/system).glob("*/*/tool_cache.json"):
            family = cache.parents[1].name
            counts = groups.setdefault(system+"/"+family, Counter())
            with redirect_stdout(StringIO()):
                tools = build_tool_registry(create_k8s_tools(
                    str(cache.parent), system=system, fault_category=family))
                if "GetAlerts" not in tools:
                    counts["unregistered"] += 1
                    continue
                raw = tools["GetAlerts"]._run()
            rows = alert_rows(str(raw))
            counts["queried"] += 1
            counts["parsed_nonempty"] += bool(rows)
            counts["cpu_signal"] += any("cpu_signal" in r for r in rows or [])
    print("COVERAGE",json.dumps(groups,sort_keys=True))


def main():
    paths = sorted((ROOT/"golden-trajectory/boutique/performance").glob("*/path1.json"))
    frozen = {p.parent.name:measure(p) for p in paths}
    assert len(frozen) == 29
    totals = Counter()
    for key,(before, after, contrasts, reads) in frozen.items():
        label = json.loads((ROOT/"process-label/boutique/performance"/key/"milestone.json").read_text())["result"]
        target = label["fault_object"]
        gold = label["root_cause"]+"@"+target
        totals["cases"] += 1
        totals["reads"] += reads
        totals["gold_present"] += gold in after
        for h, (v, decision, status) in after.items():
            totals["proposals"] += 1
            totals["decision_"+decision] += 1
            totals["changed_stop"] += before[h][1:] != (decision,status)
            for k in "BMLX":
                if before[h][0][k] != v[k]:
                    totals[k+("_gold_changed" if h==gold else "_other_changed")] += 1
            if gold not in after or h == gold:
                continue
            scope = "same_object" if h.split("@",1)[1] == target else "other_object"
            totals[scope] += 1
            totals[scope+"_different_vector"] += v != after[gold][0]
            totals[scope+"_different_stop"] += (decision,status) != after[gold][1:]
        for contrast in contrasts:
            totals["contrasts"] += 1
            totals["cpu_matches_label"] += contrast["candidates"][0] == gold
            totals["latency_coobserved"] += contrast["latency_context"] == "same_row_increase"
    print("TOTAL",json.dumps(totals,sort_keys=True))
    coverage()


if __name__ == "__main__":
    main()
