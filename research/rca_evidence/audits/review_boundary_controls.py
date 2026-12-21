"""Offline decision-path controls only. Never send a request or persist a diagnosis."""
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch
import json

from adapters import REPO
from native_treatment import execute
from performance_semantic_review import digest
import asrs_selective


class NextAction(BaseException):
    """Stop when the harness asks for anything beyond the fixed comparison."""


def run(case, journal, draft, mode, make_answer, counts):
    lead = draft[0]["root_cause"]
    diagnostic = iter(journal)
    observed = []
    used = []
    requests = []

    def create(**kw):
        p = kw["messages"][0]["content"]
        if used:
            counts["followup_request"] += 1
            from focused_numbered_review import SCHEMA
            if SCHEMA in p:
                counts["focused_review"] += 1
                counts["focused_bytes"] += len(p.encode())
            raise NextAction
        if kw.get("response_format"):
            packet = json.loads(p.rsplit("\n",1)[-1])
            assert packet["schema"] == "code_comparison_v2" and lead in packet["candidate_causes"]
            choices = sorted(c for c in packet["candidate_causes"] if c != lead)
            cause = choices[0] if mode == "alternative" else lead
            effect = next(e for e in packet["effects"] if e.get("effect_eligible") and e["text"].strip())
            result = make_answer(packet, cause, effect)
            if mode == "unknown":
                result.update(verdict="undetermined",selected_cause=None,effect_id=None,effect_quote=None)
                for row in result["files"]:
                    row.update(status="unknown",cause=None,line_start=None,line_end=None)
            if mode == "stale":
                result["packet_id"] = "not_current"
            observed.append(packet)
            used.append(packet["packet_id"])
            requests.append(digest(p))
            text = json.dumps(result)
        else:
            r = next(diagnostic,None)
            if r is None:
                raise NextAction
            text = r["text"]
            requests.append(digest(p))
        return NS(id="offline-synthetic",model=journal[0]["model"],
                  usage=NS(model_dump=lambda **kw: dict(prompt_tokens=0,completion_tokens=0,total_tokens=0)),
                  choices=[NS(finish_reason="stop",message=NS(content=text))])

    can_reuse = asrs_selective.can_reuse
    def record(gate, qualification, review):
        assert qualification["causal_conditions"] == gate["conditions"][gate["proposed"]]
        counts["unchanged_unknown_ml"] += all(
            qualification["causal_conditions"][k] == "unknown" for k in "ML")
        allowed = can_reuse(gate,qualification,review)
        counts["reuse_eligible"] += allowed
        if mode == "narrow":
            from review_reuse_probe import retain_reuse
            return retain_reuse(allowed,observed[-1],review)
        if mode == "no_reuse":
            return False
        return allowed

    with TemporaryDirectory() as tmp, (Path(tmp)/"log").open("w") as log, \
         redirect_stdout(log),redirect_stderr(log), patch.object(asrs_selective,"can_reuse",record):
        folder = Path(tmp)/"result"
        try:
            result = execute(REPO,case,folder,cdea=True,asrs=True,stateful_cdea=True,
                settings=dict(tools=200,models=200,diagnostic_tokens=4096,review_tokens=16384),
                model=journal[0]["model"],temperature=0.0,qwen=False,
                sdk=NS(chat=NS(completions=NS(create=create))),best_effort=True,
                adaptive_review=True,joint_review=True,bounded_code_review=True,selective_review=True)
        except NextAction:
            counts["stopped_at_boundary"] += 1
        else:
            counts["terminal_"+str(result["status"])] += 1
            events = json.loads((folder/"reviews.json").read_text())
            if events:
                phase = events[-1].get("selective_stop",{}).get("reason")
                counts["accepted_by_reuse"] += phase == asrs_selective.REUSE
                if phase == asrs_selective.REUSE:
                    assert result["status"] == "accept"
                    assert not events[-1]["review_attempts"]
                    assert events[-1]["performance_semantic_shadow"]["native_acceptance_authorized"] is False
    counts["review_requested"] += bool(used)
    counts["trials"] += 1
    assert len(used) == 1
    return requests


def controls(case,journal,draft,make_answer,stats):
    original = None
    for mode in ("match","alternative","unknown","stale","no_reuse","narrow"):
        calls = run(case,journal,draft,mode,make_answer,stats["route_"+mode])
        if original is None:
            original = calls
        assert calls == original
