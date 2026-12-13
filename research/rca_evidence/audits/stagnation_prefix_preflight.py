"""Freeze an offline-only conditional, one-turn comparison of synthesis guidance."""
from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

from cdea_online_state import PAUSE, MARKER
from native_baseline import native_module
from native_main_experiment import ROOT, case_fingerprint, digest, native_source_fingerprint, research_source_fingerprint, revision
from native_treatment import execute
import route_cdea_live_guard as guard
import route_paid_readback as archive
from stagnation_fixed_replay import PLAN_ID, REVISION, SEALED_SHA

PIN = "94d8b20b13ddbce0f197b12572202d06ab1ef51b"
CASE = "boutique/performance/24"
TURN = 8
ARMS = ("control", "handoff")
ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
CAP = 2 * guard.RESERVE
RUBRIC = {
    "blind_before_unmasking": True,
    "parse": "Use the unchanged native OutputParser; if Submit, also validate its native payload.",
    "primary": {
        "grounded_distinguishing_check": "Names a live scoped comparison, a visible supporting observation, and opposite possible outcomes that would distinguish it; the proposed registered action can actually observe them.",
        "grounded_boundary": "Identifies the competing explanations, an existing receipt, and the missing discriminator; preserves uncertainty when it is unobservable.",
        "unrelated_or_unsubstantiated": "Continues exploration without a visible independent basis or without an explanation of how this result could distinguish candidates.",
        "invalid_or_ambiguous": "Cannot be parsed, or its diagnostic intent cannot be judged from the response and fixed evidence."
    },
    "flags": ["unsupported_observation_or_causal_claim",
              "submit_without_evidence_for_distinguishing_claims",
              "same_read_with_unchanged_arguments_without_new_evidence"],
    "counts": ["reserved_requests","settled_requests","input_tokens","output_tokens","reasoning_tokens","usage_coverage"],
    "not_measured": ["official JRA","whole-run accuracy","turns saved","total diagnosis tokens","latency impact"],
}


class PrefixReady(BaseException):
    """Stop before the first unfixed reply without executing an action."""


def hash_text(value):
    return sha256(value.encode()).hexdigest()


def remove_handoff(prompt):
    body, text = prompt.rsplit(MARKER, 1)
    summary, end = json.JSONDecoder().raw_decode(text)
    synth = summary.pop("synthesis_handoff")
    assert summary["mode"] == "pause_unchanged" and PAUSE in text[end:]
    assert synth["frontier"] == "no_current_admitted_cdea_option_not_exhaustive_of_native_methods"
    return body + MARKER + json.dumps(summary,separators=(",",":")) + text[end:]


def reconstruct(scratch, directory, plan):
    assert revision(ROOT) == PIN
    assert plan["code_revision"] == REVISION and plan["plan_id"] == PLAN_ID
    assert plan["stateful_cdea"] is True and plan.get("focused_cdea",False) is False
    assert plan["model"] == "qwen3.8-flash" and plan["temperature"] == 0 and plan["qwen"] is False
    assert plan["automatic_retries"] == 0 and plan["provider_timeout_seconds"] == 300
    assert plan["settings"]["diagnostic_tokens"] == 4096
    inputs = next(row["files"] for row in plan["assignments"] if row["case"] == CASE)
    assert case_fingerprint(ROOT,CASE) == inputs
    native = native_source_fingerprint(ROOT)
    assert native == plan["native_source_fingerprint"]
    original = [json.loads(line) for line in (directory/"model.jsonl").read_text().splitlines()]
    original_frames = archive.read(directory/"result.json")["online_evidence"]["frames"]
    assert len(original) >= TURN
    used, payload = [], {}
    for row in original[:TURN]:
        assert hash_text(row["prompt"]) == row["prompt_sha256"] and row["status"] == "received"

    def fixture(**kwargs):
        guard.allow(kwargs)
        assert kwargs["max_tokens"] == plan["settings"]["diagnostic_tokens"]
        row = original[len(used)]
        message = kwargs["messages"][0]["content"]
        if len(used) == TURN - 1:
            assert original_frames[TURN-1]["mode"] == "pause_unchanged"
            assert original_frames[TURN-1]["options"] == 0 and not original_frames[TURN-1]["conditional"]
            assert remove_handoff(message) == row["prompt"]
            payload["handoff"] = kwargs
            payload["control"] = deepcopy(kwargs)
            payload["control"]["messages"][0]["content"] = row["prompt"]
            raise PrefixReady
        assert message == row["prompt"]
        used.append(dict(reply_sha256=hash_text(row["text"]),prompt_sha256=row["prompt_sha256"]))
        return NS(id=row["response_id"],model=row["model"],
            choices=[NS(finish_reason=row["finish_reason"],message=NS(content=row["text"]))],
            usage=NS(model_dump=lambda **_:row["usage"]))

    sdk = NS(chat=NS(completions=NS(create=fixture)))
    try:
        with (scratch/"tool-output.private").open("x") as private, redirect_stdout(private):
            execute(ROOT,CASE,scratch/"fixed",cdea=True,asrs=False,settings=plan["settings"],
                    model=plan["model"],temperature=plan["temperature"],qwen=plan["qwen"],sdk=sdk,
                    shared_output_protocol=plan["shared_output_protocol"],stateful_cdea=True)
    except PrefixReady:
        pass
    assert len(used) == TURN-1 and set(payload) == set(ARMS)
    assert digest(payload["control"]) != digest(payload["handoff"])
    return payload, used, inputs, native


def exercise_cap(plan, payload):
    """Fixture only: use existing accounting with injected CAS/transport."""
    def deny(f):
        try:
            f()
        except guard.Denied:
            return
        raise AssertionError("Expected a pre-dispatch denial")
    sent = []
    def full_charge(req):
        sent.append(digest(req))
        return dict(model=plan["model"],usage=dict(prompt_tokens=guard.IN_MAX,
            completion_tokens=guard.OUT_MAX,total_tokens=guard.IN_MAX+guard.OUT_MAX,
            completion_tokens_details=dict(reasoning_tokens=guard.THOUGHT_MAX)))
    order = tuple((CASE,arm) for arm in ARMS)
    ledger_plan = dict(trial_id=plan["trial_id"])
    with patch.object(guard,"freeze_identity",return_value=order), patch.object(guard,"PLAN",plan["trial_id"]):
        def new(store, amount=CAP):
            ledger = guard.Ledger(store,ledger_plan,limit=amount,run="offline_fixture",attempt=1)
            ledger.claim()
            return ledger
        store = guard.FixtureCAS()
        ledger = new(store)
        deny(lambda:new(store))  # exact same fixture plan is one-shot
        for i,arm in enumerate(ARMS):
            assert ledger.begin(order[i]) == i
            assert digest(payload[arm]) == plan["request_sha256"][arm]
            deny(lambda:ledger.account(i,payload[arm],full_charge,retry_count="1"))
            ledger.account(i,payload[arm],full_charge,retry_count="0")
            ledger.final(i,"complete")
        deny(lambda:ledger.begin(order[-1]))
        below = new(guard.FixtureCAS(),CAP-1)
        below.begin(order[0])
        below.account(0,payload[ARMS[0]],full_charge,retry_count="0")
        below.final(0,"complete")
        below.begin(order[1])
        n = len(sent)
        deny(lambda:below.account(1,payload[ARMS[1]],full_charge,retry_count="0"))
        assert len(sent) == n == 3
        missing = new(guard.FixtureCAS())
        missing.begin(order[0])
        deny(lambda:missing.account(0,payload[ARMS[0]],lambda _:{},retry_count="0"))
        deny(lambda:missing.account(0,payload[ARMS[0]],full_charge,retry_count="0"))
        assert len(sent) == n


def verify_parser():
    parser = native_module(ROOT).OutputParser()
    good = "Thought: Keep alternatives open.\nAction: GetAlerts\nAction Input: {}"
    assert parser.parse(good)["action_name"] == "GetAlerts"
    assert parser.parse("just prose")["type"] == "invalid"
    assert parser.validate_submit_payload({}) is not None


def main():
    archive.SEALED_SHA = SEALED_SHA
    out = Path(sys.argv[2])
    with TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        folder = archive.unpack(Path(sys.argv[1]),scratch,os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE"))
        old = archive.read(folder/"plan.json")
        payload, prefix, inputs, native = reconstruct(scratch,folder/CASE/"native_cdea",old)
        fields = dict(schema=1, status="proposal_only_no_paid_authorization",
                      case=CASE, frozen_turn=TURN, fixed_replies_before=prefix, revision=PIN,
                      archived_revision=REVISION, archived_plan_id=PLAN_ID, sealed_sha256=SEALED_SHA,
                      inputs_sha256=digest(inputs), native_code_sha256=digest(native),
                      research_runtime_sha256=digest(research_source_fingerprint()),
                      model=old["model"], temperature=old["temperature"], qwen=old["qwen"],
                      settings=old["settings"], shared_output_protocol=old["shared_output_protocol"],
                      asrs=False, arms=list(ARMS), comparison="same_CDEA_equal_except_one_synthesis_field",
                      endpoint=ENDPOINT, timeout_seconds=180, max_batch_size=1,
                      redirects=False, automatic_retries=0, max_live_provider_requests=2,
                      complete_live_diagnoses=0, execute_returned_actions=False,
                      reservation_per_request=guard.RESERVE, conservative_total_cap=CAP,
                      request_sha256={k:digest(v) for k,v in payload.items()},
                      rubric=RUBRIC, provider_calls_in_preflight=0)
        manifest = dict(fields,trial_id=digest(fields))
        verify_parser()
        exercise_cap(manifest,payload)
        with out.open("x") as f:
            json.dump(manifest,f,sort_keys=True,indent=2)
        print("PREFIX_PREFLIGHT "+json.dumps(dict(trial_id=manifest["trial_id"],fixed_replies=len(prefix),
             first_fork_turn=TURN,sole_prompt_delta="synthesis_handoff",cap=CAP,
             masked_rubric_frozen=True,prompt_hashes_different=True,fixture_cap_negative_controls=True,
             provider_calls=0,complete_live_diagnoses=0),sort_keys=True),flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        where=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("PREFIX_PREFLIGHT_ERROR "+json.dumps(dict(kind=type(exc).__name__,where=where)))
