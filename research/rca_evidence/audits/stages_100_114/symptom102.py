"""Offline attribution of first external actions. No predictions or prompts are exported."""
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from functools import lru_cache
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from survey101 import (REPO, BASE, fixture, need, stage, engine, play, registry, canonical,
                       run, tag, render, MARK, sha, encode, trajectory)
from runtime.skills import SymptomDagRegistry
from harness.context import ContextBuilder


@lru_cache(None)
def section(active):
    skills = SymptomDagRegistry.load(REPO/"agents/cloudops_skill_agent/harness/skills/boutique",
                                     expected_system="boutique")
    return ContextBuilder("", skills)._build_symptom_section(SimpleNamespace(active_symptom_id=active))


def select(s):
    return (s["action_type"] == "internal" and s["action_name"] == "SelectSymptom"
            and not s.get("error"))


def boundary(steps, start):
    """Zero-based. Never skip an error, unknown action, or submission."""
    for j in range(start, len(steps)):
        s = steps[j]
        if select(s):
            continue
        kind = s["action_type"]
        return j, kind if not s.get("error") and kind in ("tool", "submit") else "invalid"
    return len(steps), "censored"


def observe(case, ns, steps, advice):
    reg = registry(case)
    records = {r["request"]: r for r in advice}
    need(len(records) == len(advice) == len(steps)-1, "Incomplete guidance")
    active, selections, events = None, [], []
    for j, s in enumerate(steps):
        i = j+1
        need(s["step_id"] == i and section(active) in s["prompt"], "Graph section mismatch")
        row = records[i] if i > 1 else {}
        packet = row.get("packet") or {}
        if packet:
            need(render(packet) in s["prompt"], "Missing packet")
            fixture.check_source(steps, s, packet["refs"])
        if row.get("reason") == "offer" and packet.get("check"):
            c = packet["check"]
            key = canonical(c["tool"], c["arguments"], reg, ns)
            need(key is not None, "Unknown proposal")
            end, outcome = boundary(steps, j)
            first = steps[end] if outcome == "tool" else None
            actual = canonical(first["action_name"], first["action_input"], reg, ns) if first else None
            if first and actual == key:
                outcome = "match"
            next_row = records.get(i+1, {})
            carried = next_row.get("reason") == "carry" and next_row.get("packet") == packet
            need(carried == (select(s) and i < len(steps)), "Unexpected carry")
            probe = run(key, reg, i)
            events.append(dict(request=i, goals=packet["goals"], proposed=tag(key),
                               active=active is not None, selects=end-j, carry=carried,
                               summary=MARK in s["prompt"], outcome=outcome,
                               first=tag(actual) if actual else ("unmapped" if first else None),
                               probe=probe))
        if select(s):
            new = s["action_input"]["symptom_id"]
            transition = "load" if active is None else "repeat" if new == active else "switch"
            end, outcome = boundary(steps, i)
            selections.append(dict(request=i, transition=transition, next_graph=i < len(steps),
                                   next_summary=i < len(steps) and MARK in steps[i]["prompt"],
                                   outcome=outcome, gap=end-i))
            active = new
    return dict(requests=len(steps), selections=selections, events=events)


def grade(case, steps, info):
    from evaluation import load_process_annotation, agent_trajectory, evaluate_trajectory
    annotation = load_process_annotation(REPO/"process-label"/"boutique"/case[0], case[1])

    def score(seq):
        return evaluate_trajectory(annotation, agent_trajectory(dict(steps=seq)))

    def ids(e):
        return set(e.established_ids) - set(e.manual_review_milestones)

    original = trajectory(steps)
    final = score(original)
    events = []
    for event in info["events"]:
        e = event.copy()
        probe = e.pop("probe")
        j = e["request"]-1
        prefix = trajectory(steps[:j])
        before = ids(score(prefix))
        first = steps[j+e["selects"]] if e["outcome"] in ("tool", "match") else None
        gained = ids(score(prefix+[first]))-before if first else set()
        e.update(first_added=len(gained), verified=not probe["error"])
        if not probe["error"]:
            target = ids(score(prefix+[probe]))-before
            late = score(original+[dict(probe, step_id=len(steps)+1)])
            e.update(target=len(target), overlap=len(target & gained), by_end=len(target & ids(final)),
                     late_added=len(ids(late)-ids(final)),
                     closes=not final.process_complete and late.process_complete and not late.manual_review_milestones)
        events.append(e)
    return dict(info, events=events, complete=bool(final.process_complete))


def stats(rows):
    selections = [s for r in rows for s in r["selections"]]
    events = [e for r in rows for e in r["events"]]
    out = dict(traces=len(rows), requests=sum(r["requests"] for r in rows),
               selections=dict(Counter(s["transition"] for s in selections)),
               graphs=sum(s["next_graph"] for s in selections), offers=len(events))
    for key, group in [("after_select", [e for e in events if e["selects"]]),
                       ("direct", [e for e in events if not e["selects"]])]:
        out[key] = dict(outcomes=dict(Counter(e["outcome"] for e in group)),
                        carries=sum(e["carry"] for e in group), verified=sum(e["verified"] for e in group),
                        target=sum(bool(e.get("target")) for e in group),
                        overlap=sum(bool(e.get("overlap")) for e in group),
                        recovered=sum(bool(e.get("target")) and e["target"]==e["by_end"] for e in group),
                        close_at_submit=sum(e["outcome"]=="submit" and bool(e.get("closes")) for e in group))
    return out


def historical():
    expected = fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"]
    sessions, excluded = [], []
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        folder = Path(d)
        _, records = stage(folder)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root:nullcontext(rt)):
            for record, ref in zip(records, expected, strict=True):
                path = folder/str(ref["trace"])
                _, info, steps = play(record, path)
                need([sha(s["prompt"]) for s in steps]==[x["a"] for x in ref["rows"]], "Input drift")
                exact = record[-1]=="exact_receipt" and not info["drift"] and not any(
                    s.get("error") for s in trajectory(steps))
                need(exact==ref["exact"] and info["short"]==ref["short"], "Cohort drift")
                if not exact:
                    excluded.append(ref["trace"])
                    continue
                case = record[1]
                ns = fixture.read(record[0])["metadata"]["namespace"]
                with fixture.metadata_canary(REPO/"benchmark/boutique"/case[0]/case[1]) as guard:
                    q = observe(case, ns, steps, fixture.read(path/"advice.json"))
                need(not guard["label_read_attempts"], "Label read")
                sessions.append((case, steps, q, ref))
    frozen = sha(encode([s[2] for s in sessions]))
    rows = [dict(trace=ref["trace"], group=ref["group"], short=ref["short"], **grade(case, steps, q))
            for case, steps, q, ref in sessions]
    need(len(rows)==136 and len(excluded)==3, "Panel mismatch")
    return dict(frozen=frozen, excluded=excluded, exact=stats(rows),
                full=stats([r for r in rows if not r["short"]]), rows=rows)


if __name__ == "__main__":
    print(encode(historical()))
