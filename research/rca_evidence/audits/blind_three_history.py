"""Post-freeze descriptive check of past A responses only. No new trial responses."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from adapters import REPO, engine
from blind_event_coverage import require
from blind_event_evidence import orders
from blind_node_review import dump
from blind_three_arm import case_mean, parse, transition
from blind_three_replay import freeze


def verify_plan(plan):
    path = Path(__file__).resolve().parents[1]/"experiments/results/THREE_ARM_FREEZE.json"
    saved = json.loads(path.read_bytes())
    require(saved["plan"] == plan, "Frozen inputs, draft linkage or order changed")


def compare(index, answers, replies, judge):
    groups = defaultdict(list)
    paired = defaultdict(dict)
    require([len(stream) for stream in replies] == [28, 24], "Incomplete historical streams")
    for stage, bound, stream in zip(("59", "60"), answers, replies, strict=True):
        for item in stream:
            key = item["prompt_sha256"]
            require(key in index, "Not a frozen A prompt")
            row = index[key]
            old, candidate, _ = bound[key]
            result = parse(row, "A", item["text"])
            require(result["compliant"] and result["status"] == old
                    and result["choice"] == (candidate["id"] if candidate else None),
                    "Historical assessment mismatch")
            require(row["lead"] is not None, "Unbound draft")
            lead = int(judge(row["case"], row["lead"]))
            hit = int(bool(candidate) and judge(row["case"], candidate))
            kind = row["kind"]
            if kind == "target":
                kind = "ordered" if orders(row["body"]["observations"][-1]) else "empty"
            require(kind in ("ordered", "masked", "empty"), "Unexpected historical view")
            state = transition(lead, old, hit)
            groups[stage + "_" + kind].append((row, state, lead, hit))
            if kind != "empty":
                require(stage not in paired[kind, row["prefix"]], "Duplicate historical slot")
                paired[kind, row["prefix"]][stage] = (row, state)
    summary = {}
    for name, cells in groups.items():
        n = Counter(s for _, s, _, _ in cells)
        summary[name] = dict(n, inputs=len(cells), cases=len({r["case"] for r, *_ in cells}),
                             correct_before=sum(x[2] for x in cells), correct_after=sum(x[3] for x in cells),
                             case_before=case_mean((r, a) for r, _, a, _ in cells),
                             case_after=case_mean((r, b) for r, _, _, b in cells))
    require(len(paired) == 24 and all(set(v) == {"59","60"} for v in paired.values()),
            "Unpaired historical inputs")
    for kind in ("ordered", "masked"):
        both = [v for (k, _), v in paired.items() if k == kind]
        require(len(both) == 12, "Repeated denominator changed")
        summary["repeat_" + kind] = Counter(v["59"][1] + "_to_" + v["60"][1] for v in both)
    return summary


def main():
    from reconcile_blind import extract
    from blind_review_batch import verified
    from blind_event_repeat_score import main as readback
    with TemporaryDirectory() as tmp:
        extract(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz", Path(tmp))
        samples = json.loads((Path(tmp)/"views.json").read_bytes())
        verified(samples)
    with TemporaryDirectory() as tmp, engine(REPO) as rt, redirect_stdout(StringIO()):
        _, slots, plan = freeze(Path(tmp), rt, samples)
        verify_plan(plan)
    index = {k: r for r, arm, k, _ in slots if arm == "A"}
    history = {}

    def after_reconciliation(tmp, panel, answers, streams, judge):
        history.update(compare(index, answers, streams, judge))

    # The phase 60 reconciler checks both per-request settlements and the two
    # published aggregates before handing its verified streams to the analysis.
    with patch("blind_event_mechanisms.audit", after_reconciliation), redirect_stdout(StringIO()):
        readback(mechanisms=True)
    require(len(history) == 7, "Missing historical cells")
    print("AUDIT65 historical", dump(history))


if __name__ == "__main__":
    main()
