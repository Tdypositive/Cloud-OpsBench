"""Replay the native v3 harness twice. No model, planner or scoring intervention."""
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from functools import partial
from inspect import signature
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import block_models88  # noqa: F401 - disable provider creation before loading runtime
from replay99 import fixture, play, v3, stage, engine, REPO, need
from survey101 import sha


def compare(ref, record, folder, counts, changes, transitions):
    a, b = folder/"off", folder/"on"
    _, base, before = play(record, a)
    need(not (a/"gap_history.json").exists(), "Unexpected tracking by default")
    advance = v3.advance
    snapshots = []

    def inspect(acc, history, **opts):
        tracker = acc.ledger.gap_history
        need(len(tracker.frames) == len(acc.ledger.entries), "Late or missing receipt")
        view = tracker.snapshot()
        if not history:
            need(not view and not tracker.frames, "Leaked state")
        elif history[-1].action_type == "internal":
            need(view == snapshots[-1], "Internal action changed evidence")
        snapshots.append(view)
        return advance(acc, history, **opts)

    with patch.object(fixture, "execute", partial(fixture.execute, gap_lifecycle=True)), \
            patch.object(v3, "advance", inspect):
        _, trial, after = play(record, b)
    need(base == trial, "Trace drift")
    for name in ("advice", "ledger", "observations", "reviews"):
        need(fixture.read(a/(name+".json")) == fixture.read(b/(name+".json")), name)
    side = fixture.read(b/"gap_history.json")
    ledger = fixture.read(b/"ledger.json")
    need(side["initial"]["status"] == "open", "No initial question")
    need([e["step"] for e in ledger] == [f["step"] for f in side["frames"]], "Receipt mismatch")
    counts["trajectories"] += 1
    counts["exact"] += int(ref["exact"])
    counts["with_scoped_state"] += int(any(snapshots))
    counts["receipts"] += len(ledger)
    by_step = {e["step"]:e for e in ledger}
    for frame in side["frames"]:
        counts["unbound_candidate_observations"] += len(frame["unbound"])
        for row in frame["changes"]:
            need(all(0 < r <= frame["step"] for r in row["refs"]), "Future evidence")
            if row["status"] == "actionable":
                need(row["verdict"] == "unknown" and row["checks"], "Missing feasible check")
                for wire in row["checks"]:
                    need(wire["basis"] <= frame["step"] and by_step[wire["basis"]]["status"] == "observed",
                         "Check lacks current source")
            if row["status"] == "resolved":
                need(row["refs"] and row["verdict"] in ("supported", "refuted"), "Unsupported resolution")
            changes[row["status"]] += 1
            if row["previous"] and row["previous"] != row["status"]:
                counts["status_changes"] += 1
                transitions[row["previous"]+"->"+row["status"]] += 1
    for x, y, prior, view in zip(before, after, ref["rows"], snapshots, strict=True):
        need(sha(x["prompt"]) == prior["a"] and x["prompt"] == y["prompt"], "Input changed")
        need(fixture.signature(x) == fixture.signature(y)
             and x["raw_model_output"] == y["raw_model_output"], "Action changed")
        counts["requests"] += 1
        counts["requests_with_scoped_state"] += int(bool(view))
        counts["requests_with_actionable"] += int(any(r["status"]=="actionable" for r in view))
        if x["action_name"] == "SelectSymptom":
            counts["symptom_selections"] += 1


def main():
    need(signature(fixture.execute).parameters["gap_lifecycle"].default is False, "Default changed")
    expected = fixture.read(REPO/"research/rca_evidence/experiments/results/STATE_GUIDANCE.json")["traces"]
    counts, changes, transitions = Counter(), Counter(), Counter()
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        root = Path(tmp)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root: nullcontext(rt)):
            for ref, record in zip(expected, records, strict=True):
                compare(ref, record, root/str(ref["trace"]), counts, changes, transitions)
    print(json.dumps(dict(totals=counts, updates_including_initial=changes, transitions=transitions), sort_keys=True))
    need(counts["trajectories"] == 139 and counts["requests"] == 909, "Cohort drift")
    need(counts["status_changes"] and counts["requests_with_actionable"], "No usable changes")
    need(counts["with_scoped_state"] > 0 and counts["symptom_selections"] > 0, "Vacuous test")


if __name__ == "__main__":
    main()
