"""Shadow control only. Keep v3 and the first rationale fixed. Change one post-selection input."""
from contextlib import nullcontext, redirect_stdout
from functools import partial
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cdea_gap_decision as decision
from symptom102 import REPO, BASE, fixture, stage, engine, play, need, sha, render, encode, section


def after(ledger, history, previous, current, prompt, fmt, original):
    if not history or current.get("reason")!="carry" or previous.get("reason")!="offer":
        return ""
    last = history[-1]
    packet = previous.get("packet")
    if (last.action_type!="internal" or last.action_name!="SelectSymptom" or last.error
            or previous["request"]!=last.step_id or current["request"]!=last.step_id+1
            or not packet or current.get("packet")!=packet or not packet.get("check")
            or render(packet) not in last.prompt or section(last.action_input["symptom_id"]) not in prompt):
        return ""
    # Validate the original sources against the CURRENT input and unchanged ledger.
    note = original(ledger, history[:-1], previous, prompt, fmt)
    if not note or note not in last.prompt or decision.MARK in prompt:
        return ""
    return note


def trial(record, folder, ref, notes):
    original = decision.rationale
    previous, changes = {}, []

    def treatment(ledger, history, advice, prompt, fmt):
        nonlocal previous
        normal = original(ledger, history, advice, prompt, fmt)
        extra = after(ledger, history, previous, advice, prompt, fmt, original)
        previous = advice
        need(not (normal and extra), "Duplicate explanation")
        changes.append(extra)
        return normal + extra

    with patch.object(fixture, "execute", partial(fixture.execute, decision_gap=True)):
        _, left, a = play(record, folder/"base")
        with patch.object(decision, "rationale", treatment):
            _, right, b = play(record, folder/"trial")
    need(left==right, "Trace change")
    for name in ("advice.json", "ledger.json"):
        need(fixture.read(folder/"base"/name)==fixture.read(folder/"trial"/name), "State change")
    known = {row["request"]: row["b"] for row in notes["notes"]}
    results = []
    for i,(u,v,extra,base) in enumerate(zip(a,b,changes,ref["rows"],strict=True),1):
        x,y = u["prompt"],v["prompt"]
        need(sha(x)==known.get(i,base["a"]), "101.3 input drift")
        need(y==x.removesuffix(fixture.REMINDER)+extra+fixture.REMINDER, "Unexpected input delta")
        need(all(u[k]==v[k] for k in ("action_name","action_type","action_input","error","observation")),
             "Changed recorded action or observation")
        if extra:
            need(i-1 in known and y.count(decision.MARK)==1, "Unbound carry")
            results.append(dict(trace=ref["trace"], request=i, chars=len(extra), a=sha(x), b=sha(y)))
    return results


def audit():
    refs = fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"]
    notes = fixture.read(BASE/"experiments/results/GAP_PAIRS101.json")["rows"]
    changes = []
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        root = Path(d)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root:nullcontext(rt)):
            for record, ref, note in zip(records, refs, notes, strict=True):
                need(ref["trace"]==note["trace"], "Wrong trace")
                changes.extend(trial(record, root/str(ref["trace"]), ref, note))
    return dict(requests=sum(len(r["rows"]) for r in refs), changed=len(changes),
                chars=sum(c["chars"] for c in changes), rows=changes)


if __name__=="__main__":
    print(encode(audit()))
