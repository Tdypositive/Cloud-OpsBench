"""Rebuild only the hypothetical next input after a registered internal selection."""
from contextlib import nullcontext, redirect_stdout
from functools import partial
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from gap_panel101 import BASE, REPO, order, stage, need, engine, fixture, play, sha
from cdea_gap_decision import MARK
from symptom102 import select, section, render, encode
from runtime.core import OutputParser


def reconstruct(rec, root, entry, arm, answer):
    parsed = OutputParser().parse(answer)
    need(parsed.get("type")=="tool" and parsed.get("action_name")=="SelectSymptom",
         "Not an internal action")
    symptom = parsed["action_input"]["symptom_id"]
    n = entry["request"]
    saved = fixture.read(rec[0])
    old = saved["steps"][:rec[2]]
    # A fixture Submit ends the local harness so it writes the next prompt to disk.
    # It is discarded and must NEVER count as a model decision.
    saved["steps"] = old[:n-1]+[dict(action_type="internal", action_name="SelectSymptom",
                                     raw_model_output=answer), old[-1]]
    root.mkdir()
    path = root/"prefix.json"
    path.write_text(json.dumps(saved))
    with patch.object(fixture, "execute", partial(fixture.execute, decision_gap=arm=="b")):
        _, info, steps = play((path, rec[1], n+1, *rec[3:]), root/"out")
    need(len(steps)==n+1 and not info["short"] and not info["drift"] and select(steps[n-1]),
         "Invalid branch")
    first, following = steps[n-1]["prompt"], steps[n]["prompt"]
    need(sha(first)==entry[arm] and section(None) in first and section(symptom) in following,
         "Source input or graph mismatch")
    advice = fixture.read(root/"out/advice.json")
    packet = entry["advice"]
    carried = bool(packet and advice[-1]["reason"]=="carry" and advice[-1]["packet"]==packet
                   and render(packet) in following)
    need(carried==bool(packet) and (packet or not advice[-1]["packet"]), "Carry mismatch")
    return dict(before=MARK in first, after=MARK in following, graph=True, carry=carried,
                chars_before=len(first), chars_after=len(following), next_hash=sha(following))


def collect():
    from score_gap101 import cases, read_artifact
    panel, bank, payloads = cases()
    original = fixture.read(BASE/"experiments/results/GAP_PANEL_RESULTS.json")
    replies, account = read_artifact(os.environ["EVENT_RUN"],os.environ["EVENT_PLAN"],bank,payloads)
    need(account==original["account"] and len(replies)==40, "Incomplete receipts")
    rows = []
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root:nullcontext(rt)):
            for j, ((rep, i, arm), reply, result) in enumerate(zip(
                    order(panel), replies, original["rows"], strict=True)):
                entry = panel[i]
                need(reply["prompt_sha256"]==entry[arm] and
                     [result[k] for k in ("index","rep","arm","trace")]==[j,rep+1,arm,entry["trace"]],
                     "Receipt mismatch")
                answer = reply["text"]
                chosen = OutputParser().parse(answer).get("action_name")=="SelectSymptom"
                need(chosen==(result["status"]=="symptom"), "Action mismatch")
                if chosen:
                    data = reconstruct(records[entry["trace"]-1], root/str(j), entry, arm, answer)
                    rows.append(dict(index=j, trace=entry["trace"], arm=arm, kind=entry["kind"], **data))
    need(len(rows)==19, "Selection count mismatch")
    return dict(rows=rows, observed_followups=0)


if __name__ == "__main__":
    with redirect_stdout(StringIO()):
        report = collect()
    for row in report["rows"]:
        print("PANEL102", encode(row))
