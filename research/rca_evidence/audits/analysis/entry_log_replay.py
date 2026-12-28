"""Paired fixed trajectories. The additional question is replay-only."""
from collections import Counter
from functools import partial
from replay_link_context import (ROOT, build_tool_registry, create_k8s_tools,
                                 json, patch, replay, graded_decide, evaluate_snapshot_candidates)
from cdea_diagnostic_goals import question_batches
from cdea_comparison_inputs import comparison_inputs
from performance_context_sources import log_context, _summary
from asrs_performance import alert_rows
from datetime import datetime


def trial(path, enabled):
    registry = build_tool_registry(create_k8s_tools(
        str(ROOT/"benchmark/boutique/performance"/path.parent.name),
        system="boutique", fault_category="performance"))
    rows = json.loads(path.read_text())["diagnostic_trace"]
    result = {}
    def inspect(ledger):
        result["ledger"] = ledger
        result["comparison"] = comparison_inputs(ledger)
        result["logs"] = {}
        for e in ledger.entries:
            if e["step"] < 0 and e["tool"] == "GetErrorLogs":
                name = e["args"]["service_name"]
                raw = ledger.raw(e["step"])
                signals = log_context(raw, summary=True)["signals"]
                overlap = set()
                windows = {tuple(row["window"].split(" ~ ")) for a in ledger.entries
                           if a["tool"] == "GetAlerts" and a["status"] == "observed"
                           for row in alert_rows(ledger.raw(a["step"])) or []
                           if row["target"] == "app/"+name}
                for pattern in _summary(raw)["patterns"] if signals else []:
                    sample = pattern["sample"]
                    try:
                        clock = datetime.fromisoformat(sample.split()[0]).strftime("%Y-%m-%d %H:%M:%S")
                    except ValueError:
                        continue
                    if any(a <= clock <= b for a,b in windows):
                        overlap.update(log_context([sample])["signals"])
                result["logs"][name] = [signals, sorted(overlap)]
    with patch("cdea_diagnostic_goals.question_batches",
               partial(question_batches, probe_entry=enabled)):
        result.update(replay(rows, registry, "boutique", True, observe=inspect))
    return result


def main():
    totals = Counter()
    for path in sorted((ROOT/"golden-trajectory/boutique/performance").glob("*/path1.json")):
        before, after = (trial(path, mode) for mode in (False, True))
        totals["cases"] += 1
        for tag, row in (("control",before), ("probe",after)):
            totals[tag+"_reads"] += len(row["reads"])
            totals[tag+"_chars"] += sum(r["chars"] for r in row["reads"])
        identities = set(before["verdicts"]) | set(after["verdicts"])
        totals["cases_with_candidates"] += bool(identities)
        for identity in sorted(identities):
            cause, target = identity.split("@", 1)
            proposal = dict(root_cause=cause, fault_object=target)
            decisions = []
            for arm in (before, after):
                candidates = evaluate_snapshot_candidates(
                    arm["ledger"], [proposal], None, {}, observable=True)
                assert any(c.identity == identity for c,_ in candidates)
                probe = graded_decide(candidates, proposed=identity, format_valid=True, observable=True)
                decisions.append((probe["decision"],probe.get("terminal_status")))
            totals["paired_proposals"] += 1
            totals["paired_proposals_changed"] += decisions[0] != decisions[1]
            if before["reads"] != after["reads"]:
                totals["proposals_on_changed_reads"] += 1
        for field in ("comparison","verdicts","reads"):
            totals[field+"_changed"] += before[field] != after[field]

        totals["candidate_display_changed"] += any(
            x["visible_candidates"] != y["visible_candidates"]
            for x,y in zip(before["frames"],after["frames"],strict=True))
        for name in after["logs"].keys() - before["logs"].keys():
            signals, overlap = after["logs"][name]
            totals["additional_summaries"] += 1
            totals["with_signal"] += bool(signals)
            totals["display_clock_overlap_only"] += bool(overlap)
            print("ADDED",path.parent.name,signals,overlap)
    assert totals["cases"] == 29
    print("TOTAL",json.dumps(totals,sort_keys=True))


if __name__ == "__main__":
    main()
