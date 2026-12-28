"""Replay the complete frozen 103 panel. Require provenance for each newly available name."""

from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import block_models88  # noqa: F401
import prospective103 as old
from prospective103 import REPO, BASE, fixture, stage, engine, need, sha, encode, registry, canonical
from opportunities98 import options
from dependencies108 import parameter


def verify(prediction, result):
    """The newly named read must be derivable from the first return alone."""
    data, case, before, reads, _, _ = result
    if not prediction or len(reads) < 2 or not data["usable_second"]:
        return False
    reg = registry(case)
    ns = prediction["namespace"]
    first, second = [canonical(s["action_name"], s["action_input"], reg, ns) for s in reads[:2]]
    need(first == prediction["action"], "Wrong first action")
    args = json.loads(second[1])
    if (
        args.get("resource_type") != prediction["resource"]
        or not args.get(prediction["requires"])
        or args.get("namespace") != ns
    ):
        return False
    return not data["prior"] and data["available"] and second in options(reads[:1], ns, reg)


def main():
    refs = fixture.read(BASE / "experiments/results/STATE_GUIDANCE.json")["traces"]
    sessions, predictions = [], []
    original = old.forecast

    def monitor(ledger, advice):
        hint = original(ledger, advice)
        if hint is not None:
            local.append(parameter(ledger, advice, reg))
        return hint

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root: nullcontext(rt)):
            for rec, ref in zip(records, refs, strict=True):
                reg, local = registry(rec[1]), []
                with patch.object(old, "forecast", monitor):
                    plans = old.predict(rec, root / str(ref["trace"]), ref)
                if ref["exact"]:
                    need(len(plans) == len(local), "Forecast count drift")
                    sessions.extend(plans)
                    predictions.extend(local)
            need(len(sessions) == 88, "Panel drift")
            seal = sha(encode([(r, p) for (r, *_), p in zip(sessions, predictions, strict=True)]))
            original_seal = sha(encode([(r, k) for r, _, _, _, k in sessions]))
            rules = rt.component.load_rules()
            probes = [old.probe(s, rt, rules) for s in sessions]
            verified = [verify(p, r) for p, r in zip(predictions, probes, strict=True)]
    frozen = sha(encode([(d, c, r, s, o) for d, c, _, r, s, o in probes]))
    # Read previous scores only after all predictions and held-return tests.
    control = fixture.read(BASE / "experiments/results/FORECAST103.json")
    need(original_seal == control["predictions"] and frozen == control["frozen"], "103 replay drift")
    history = fixture.read(BASE / "experiments/results/SYMPTOM_HISTORY102.json")["rows"]
    events = {(r["trace"], e["request"]): e for r in history for e in r["events"]}
    known = {r["group"] for r in history if any(e["outcome"] == "submit" for e in r["events"])}
    grades = [
        old.grade(probe, events[probe[0]["trace"], probe[0]["request"]], known) for probe in probes
    ]
    need(grades == control["rows"], "103 grade drift")
    rows = []
    for (r, *_), p, v, c in zip(probes, predictions, verified, grades, strict=True):
        need((r["trace"], r["request"]) == (c["trace"], c["request"]), "Unpaired control")
        rows.append(
            dict(
                trace=r["trace"],
                request=r["request"],
                predicted=bool(p),
                verified=v,
                unlocked=c["unlocked"],
                failed=c["failed"],
                dependent=c["dependent"],
                correct_verified=v and c["dependent"],
            )
        )
    counts = {k: sum(r[k] for r in rows) for k in rows[0] if k not in ("trace", "request")}
    counts.update(
        n=len(rows),
        false_positive=sum(r["predicted"] and not r["verified"] for r in rows),
        missed_unlock=sum(r["unlocked"] and not r["verified"] for r in rows),
    )
    for name in ("predicted", "verified", "correct_verified"):
        counts[name + "_cases"] = len(
            {tuple(probe[1]) for probe, r in zip(probes, rows, strict=True) if r[name]}
        )
    return dict(
        seal=seal, prior_predictions=original_seal, prior_outcomes=frozen, counts=counts, rows=rows
    )


if __name__ == "__main__":
    with redirect_stdout(StringIO()):
        report = main()
    print(encode(report))
