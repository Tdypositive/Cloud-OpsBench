"""Paired v3 native replay, local fixtures only. Emit no prompts, objects or answers."""
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from functools import partial

import cdea_state_summary as summary
from replay99 import REPO, stage, engine, fixture, play, need, trajectory, v3

BASE = Path(__file__).resolve().parents[1]


def sha(s):
    return sha256(s.encode()).hexdigest()


def run_pair(index, record, work):
    # Both arms take phase 99's v3 path, with its extra reminder disabled.
    original = summary.project
    plan = v3.advance
    rows, states = [], []

    def capture(ledger, history, advice, prompt, fmt):
        before = summary.fingerprint(ledger.state)
        kind, data, refs = original(ledger, history, advice, prompt, fmt)
        need(before == summary.fingerprint(ledger.state), "Ledger mutation")
        block = summary.render(kind, data, refs)
        if data and not block:
            kind = "length"
        changes = ledger.state["P"]["changes"] if history and history[-1].action_type == "tool" else []
        rows.append(dict(reason=kind, v3=advice.get("reason", "initial"), refs=refs,
                         goals=sorted((advice.get("packet") or {}).get("goals", [])),
                         delta=sorted([axis, old or "unknown", new or "unknown"]
                                      for _, axis, old, new in changes),
                         candidates=len(ledger.state["V"]),
                         local_tests=len(data.get("local_tests", {})), block=block))
        return kind, data, refs

    def monitor(acc, history, **opts):
        text = plan(acc, history, **opts)
        states.append(summary.fingerprint(acc.ledger.state))
        return text

    with patch.object(v3, "advance", monitor):
        _, info, a = play(record, work/"A")
        with patch.object(fixture, "execute", partial(fixture.execute, state_summary=True)), patch.object(
                summary, "project", capture):
            _, trial, b = play(record, work/"B")
    need(info == trial and states[:len(a)] == states[len(a):], "Changed trajectory or state")
    for file in ("ledger.json", "advice.json"):
        need(fixture.read(work/"A"/file) == fixture.read(work/"B"/file), "Changed evidence or policy")
    for n, (u, v, row) in enumerate(zip(a, b, rows, strict=True), 1):
        block = row.pop("block")
        x, y = u["prompt"], v["prompt"]
        need(summary.MARK not in x and y == x.removesuffix(fixture.REMINDER)+block+fixture.REMINDER,
             "Unexpected input change")
        need(fixture.signature(u) == fixture.signature(v) and
             u["raw_model_output"] == v["raw_model_output"], "Answer drift")
        if block:
            fixture.check_source(b, v, row["refs"])
        row.update(request=n, a=sha(x), b=sha(y), chars=len(block), base_bytes=len(x.encode()))
    exact = record[-1] == "exact_receipt" and not info["drift"] and all(
        not s.get("error") for s in trajectory(a))
    return dict(trace=index, short=info["short"], drift=len(info["drift"]),
                tools=info["tools"], exact=exact, rows=rows)


def stats(traces):
    rows = [s for r in traces for s in r["rows"]]
    active = [r for r in traces if any(s["chars"] for s in r["rows"])]
    return dict(traces=len(traces), requests=len(rows), tools=sum(r["tools"] for r in traces),
                cases=len({r["group"] for r in traces}), affected=len(active),
                affected_cases=len({r["group"] for r in active}),
                wrong=sum(not r["correct"] for r in active), right=sum(r["correct"] for r in active),
                reasons=Counter(s["reason"] for s in rows),
                v3=Counter(s["v3"] for s in rows if s["chars"]),
                blocks=sum(bool(s["chars"]) for s in rows), chars=sum(s["chars"] for s in rows),
                base_bytes=sum(s["base_bytes"] for s in rows), peak=max((s["chars"] for s in rows),default=0))


def main():
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        root = Path(d)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root:nullcontext(rt)):
            traces = [run_pair(i, rec, root/str(i)) for i, rec in enumerate(records, 1)]
    frozen = summary.fingerprint(traces)
    previous = fixture.read(BASE/"experiments/results/PENDING_CHECKS.json")
    groups = {}
    for rec, row, ref in zip(records, traces, previous["rows"], strict=True):
        need(all(row[k] == ref[k] for k in ("trace","tools","drift","short","exact")) and
             len(row["rows"]) == ref["requests"] and rec[1][0] == ref["family"], "Different archive")
        row.update(group=groups.setdefault(tuple(rec[1]),row["trace"]),
                   family=ref["family"], correct=ref["correct"])
    exact = [r for r in traces if r["exact"]]
    full = [r for r in exact if not r["short"]]
    totals = stats(traces)
    need([totals[k] for k in ("traces","cases","requests","tools")] == [139,96,909,639]
         and len(exact) == 136 and len(full) == 131, "Cohort mismatch")
    return dict(frozen=frozen, all=totals, exact=stats(exact), full=stats(full)), traces


if __name__ == "__main__":
    result, traces = main()
    print(json.dumps(result, indent=2, sort_keys=True).rstrip()[:-1].rstrip()+',\n  "traces": [')
    print(",\n".join("    "+summary.encode(r) for r in traces))
    print("  ]\n}")
