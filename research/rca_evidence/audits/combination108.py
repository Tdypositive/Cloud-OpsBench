"""Prospective dependency observation in 107 plus independent paired receipt ablation."""

from collections import Counter
from contextlib import nullcontext, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import block_models88  # noqa: F401
import tiktoken
import fixed107 as fixed
from fixed107 import REPO, fixture, stage, engine, need, sha, encode, PlacementLedger, registry
from cdea_supplement import Supplements, canonical
from dependencies108 import composition
from opportunities98 import run

BASE = REPO / "research/rca_evidence"


def collect(rec, ref, path, tok, rt):
    # Observe the live planning boundary, before the executor receives either wire.
    original = Supplements.plan
    forecasts = []

    def monitor(self, acc, *args):
        plan = original(self, acc, *args)
        if not self.selective and plan["reason"] == "selected":
            before = encode(plan)
            pair = composition(acc.ledger, plan, acc.registry)
            need(encode(plan) == before, "Forecast mutated the direct plan")
            forecasts.append(
                dict(
                    parent=plan["native"],
                    binding=any(t["axis"] == "B" for t in plan["targets"]),
                    pair=pair,
                )
            )
        return plan

    with patch.object(Supplements, "plan", monitor):
        sample = fixed.collect(rec, ref, path, tok, rt)
    if sample.strict:
        rows = sample.arms["direct"].obs
        need(
            [p["parent"] for p in forecasts] == [-r["step"] for r in rows if r["step"] < 0],
            "Unpaired read",
        )
        sample.ns = fixture.read(rec[0])["metadata"]["namespace"]
    sample.forecasts = forecasts
    return sample


def step(row):
    return dict(
        step_id=row["step"],
        action_type="tool",
        action_name=row["tool"],
        action_input=row["arguments"],
        observation=row["observation"],
        error=row["error"],
    )


def state(seq, pair, rt, rules, ns):
    ledger = PlacementLedger(ns, rt.component, rules)
    for item in seq:
        ledger.append(NS(prompt="", **item))
    out = {}
    for c, info in ledger.evaluated:
        if (
            c.identity in pair["candidates"]
            and info.get("candidate_source") == "observed"
            and tuple(info.get("competition_scope_key") or ()) == pair["scope"]
        ):
            proof = info["conditions"]
            out[c.identity] = {
                axis: (proof[axis]["verdict"], sorted(proof[axis].get("positive", ()))) for axis in "BM"
            }
    return out


def joint(view):
    return {name for name, row in view.items() if all(row[k][0] == "supported" for k in "BM")}


def verified(views, ref, other):
    """Require both receipt references and loss of the same joint support in each deletion."""
    paired = views["both"]
    exclusive = joint(paired).difference(*(joint(views[k]) for k in ("empty", "first", "second")))
    return sorted(
        n for n in exclusive if ref in paired[n]["B"][1] and {ref, other} <= set(paired[n]["M"][1])
    )


def probe(sample, forecast, rt, rules):
    pair, parent = forecast["pair"], forecast["parent"]
    ns, reg = sample.ns, registry(sample.case)
    rows = sample.arms["direct"].obs
    pos = next(j for j, r in enumerate(rows) if r["step"] == -parent)

    def key(row):
        return canonical(row["tool"], row["arguments"], reg, ns)

    need(key(rows[pos]) == pair["action"] and rows[pos - 1]["step"] == parent, "Parent mismatch")
    before = list(map(step, rows[:pos]))
    first = step(rows[pos])
    with fixture.metadata_canary(REPO / "benchmark/boutique" / sample.case[0] / sample.case[1]) as guard:
        second = run(pair["companion"], reg, parent + 1)
    need(not guard["label_read_attempts"], "Label access")

    def view(seq):
        return state(seq, pair, rt, rules, ns)

    # These are isolated snapshot forks, never an execution policy.
    views = {
        k: view(before + suffix)
        for k, suffix in (
            ("empty", []),
            ("first", [first]),
            ("second", [second]),
            ("both", [first, second]),
        )
    }
    swapped = view(before + [dict(second, step_id=-parent), dict(first, step_id=parent + 1)])
    confirmed = verified(views, -parent, parent + 1)
    available = [r for r in rows[pos + 1 :] if key(r) == pair["companion"] and r["status"] == "observed"]
    later = [r for r in available if r["step"] > 0]
    need(all(r["observation"] == second["observation"] for r in available), "Companion drift")
    # Delete the first read and, separately, all equivalent copies of the partner.
    full = view(list(map(step, rows)))
    no_first = view([step(r) for r in rows if r["step"] != -parent])
    no_second = view([step(r) for r in rows if key(r) != pair["companion"]])
    held = sorted(
        n
        for n in joint(full) - joint(no_first) - joint(no_second)
        if -parent in full[n]["B"][1]
        and -parent in full[n]["M"][1]
        and any(r["step"] in full[n]["M"][1] for r in later)
    )
    statuses = {v["M"][0] for v in views["both"].values()}
    return dict(
        confirmed=confirmed,
        held=held,
        empty=sorted(joint(views["empty"])),
        first=sorted(joint(views["first"])),
        second=sorted(joint(views["second"])),
        combined=sorted(joint(views["both"])),
        reversed=sorted(joint(swapped)),
        failure=bool(first["error"] or second["error"]),
        split={"supported", "refuted"} <= statuses,
        native=bool(later),
        extra=any(r["step"] < 0 for r in available),
        targets=len(pair["candidates"]),
    )


def grade(samples, results):
    from evaluation import load_ground_truth, prediction_scores

    control = fixed.summarize(samples)
    need(control == fixture.read(BASE / "experiments/results/FIXED107.json"), "107 control changed")
    rows = []
    for s, old in zip((s for s in samples if s.strict), control["rows"], strict=True):
        need(s.trace == old["trace"], "Pairing drift")
        label = load_ground_truth(REPO / "process-label/boutique" / s.case[0], s.case[1])

        def correct(name):
            cause, sep, obj = name.partition("@")
            return bool(
                sep and prediction_scores([dict(root_cause=cause, fault_object=obj)], label)["JRA"]
            )

        hits = []
        for f in s.forecasts:
            if not f["pair"]:
                continue
            p = results[s.trace, f["parent"]]
            goals = list(map(correct, p["confirmed"]))
            hits.append(
                dict(
                    parent=f["parent"],
                    targets=p["targets"],
                    failed=p["failure"],
                    native=p["native"],
                    other_supplement=p["extra"],
                    any_joint=bool(p["confirmed"]),
                    correct=any(goals),
                    wrong=not all(goals),
                    held_correct=any(map(correct, p["held"])),
                    split=p["split"],
                    order_delta=p["combined"] != p["reversed"],
                    **{k: len(p[k]) for k in ("empty", "first", "second", "combined", "confirmed")},
                )
            )
        d = old["direct"]
        rows.append(
            dict(
                trace=s.trace,
                draft_correct=old["draft_correct"],
                extras=d["extras"],
                binding=any(f["binding"] for f in s.forecasts),
                marked=bool(hits),
                delayed=bool(d.get("delayed")),
                given_wrong=bool(d["new_wrong"]),
                duplicate=d.get("later_native_duplicate", 0),
                probes=hits,
            )
        )
    probes = [p for r in rows for p in r["probes"]]
    totals = Counter(
        traces=len(rows),
        actions=sum(r["extras"] for r in rows),
        predicted=len(probes),
        marked=sum(r["marked"] for r in rows),
        delayed=sum(r["delayed"] for r in rows),
        recovered=sum(r["delayed"] and r["marked"] for r in rows),
        different_from_binding=sum(r["binding"] != r["marked"] for r in rows),
        only_wrong_fixed=sum(r["marked"] and r["given_wrong"] and not r["delayed"] for r in rows),
        wrong_draft_delayed=sum(r["marked"] and r["delayed"] and not r["draft_correct"] for r in rows),
        marked_cases=len({tuple(s.case) for s in samples if any(f["pair"] for f in s.forecasts)}),
    )
    cases = {s.trace: tuple(s.case) for s in samples if s.strict}
    for label, predicate in {
        "delayed_cases": lambda r: r["delayed"],
        "held_correct_cases": lambda r: any(p["held_correct"] for p in r["probes"]),
        "isolated_correct_cases": lambda r: any(p["correct"] for p in r["probes"]),
        "only_wrong_cases": lambda r: r["marked"] and r["given_wrong"] and not r["delayed"],
    }.items():
        totals[label] = len({cases[r["trace"]] for r in rows if predicate(r)})
    for p in probes:
        totals.update({k: int(v) for k, v in p.items() if type(v) == bool})
        totals.update(
            {k + "_nonempty": int(bool(p[k])) for k in ("empty", "first", "second", "combined")}
        )
        totals.update(mixed=int(p["correct"] and p["wrong"]))
    totals["only_wrong_fixed_correct_draft"] = sum(
        r["marked"] and r["given_wrong"] and not r["delayed"] and r["draft_correct"] for r in rows
    )
    totals["missed_after_deletion"] = sum(
        r["delayed"] and not any(p["held_correct"] for p in r["probes"]) for r in rows
    )
    return dict(counts=dict(totals), rows=rows)


def main():
    refs = fixture.read(BASE / "experiments/results/STATE_GUIDANCE.json")["traces"]
    tok = tiktoken.get_encoding("cl100k_base")
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        root = Path(tmp)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root: nullcontext(rt)):
            samples = [
                collect(rec, ref, root / str(ref["trace"]), tok, rt)
                for rec, ref in zip(records, refs, strict=True)
            ]
            seal = sha(encode([(s.trace, s.forecasts) for s in samples]))
            rules = rt.component.load_rules()
            results = {
                (s.trace, f["parent"]): probe(s, f, rt, rules)
                for s in samples
                for f in s.forecasts
                if f["pair"]
            }
        frozen = sha(encode([(k, v) for k, v in results.items()]))
        report = grade(samples, results)
    print(encode(dict(report, seal=seal, outcomes=frozen)))


if __name__ == "__main__":
    main()
