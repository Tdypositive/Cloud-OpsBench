"""Replay the completed, byte-verified pair using only fixed diagnostic replies."""
from contextlib import redirect_stdout
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import re

from replay_difference import require_equal
from cdea_context_matrix import unfold
from overnight_pair_readback import FROZEN, PLAN, SEALED, CASES
from native_main_experiment import ROOT
from native_treatment import execute
import route_paid_readback as archive


SECTION = "\n\n## CDEA unresolved diagnostic questions\n"


def reverse_projection(prompt):
    if SECTION not in prompt:
        return prompt
    assert prompt.count(SECTION) == 1
    before, body = prompt.split(SECTION)
    if not body.startswith("["):
        return prompt
    questions, index = json.JSONDecoder().raw_decode(body)
    restored = json.dumps([unfold(q) for q in questions], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return before + SECTION + restored + body[index:]


def invalid_shape(row):
    text = row.get("text") or ""
    return dict(finish=row["finish_reason"] if row["finish_reason"] in ("stop", "length") else "other",
                empty=not text.strip(), action_headers=len(re.findall(r"(?im)^\s*Action\s*:", text)),
                argument_headers=len(re.findall(r"(?im)^\s*Action Input\s*:", text)),
                submit_headers=len(re.findall(r"(?im)^\s*Submit\s*:", text)))


def run_case(directory, original, case, plan):
    old = archive.read(original/"result.json")
    archived = [json.loads(line) for line in (original/"model.jsonl").read_text().splitlines()]
    expected = archive.read(original/"trace.json")["steps"]
    assert len(archived) == len(expected) == old["model_calls"]
    assert all(row["prompt"] == step["prompt"]
               and sha256(row["prompt"].encode()).hexdigest() == row["prompt_sha256"]
               and row["status"] == "received" for row, step in zip(archived, expected, strict=True))
    prompts = []

    def fixed_reply(**kwargs):
        row = archived[len(prompts)]
        assert kwargs["model"] == plan["model"] and kwargs["temperature"] == plan["temperature"]
        assert kwargs["max_tokens"] == plan["settings"]["diagnostic_tokens"]
        prompts.append(kwargs["messages"][0]["content"])
        return SimpleNamespace(id=row["response_id"], model=row["model"],
            choices=[SimpleNamespace(finish_reason=row["finish_reason"],
                                     message=SimpleNamespace(content=row["text"]))],
            usage=SimpleNamespace(model_dump=lambda **_: row["usage"]))

    sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fixed_reply)))
    output = directory/"replay"/case
    with (directory/"native-output.private").open("a") as private, redirect_stdout(private):
        assert plan.get("stateful_cdea") is True
        new = execute(ROOT,case,output,cdea=True,asrs=False,settings=plan["settings"],
                      model=plan["model"],temperature=plan["temperature"],qwen=plan["qwen"],sdk=sdk,
                      shared_output_protocol=plan["shared_output_protocol"],stateful_cdea=True)
    assert new["status"] == old["status"] and new["predictions"] == old["predictions"]
    assert new["tools"] == old["tools"] and new["model_calls"] == old["model_calls"] == len(prompts)
    assert archive.read(original/"ledger.json") == archive.read(output/"ledger.json")
    def actions(steps):
        return [(s["action_type"],s["action_name"],s["action_input"],s["error"]) for s in steps]
    assert actions(expected) == actions(archive.read(output/"trace.json")["steps"])
    assert not archive.read(output/"reviews.json")
    for name in ("observations.json","advice.json"):
        require_equal(name, archive.read(original/name), archive.read(output/name))
    actual = archive.read(output/"result.json")["online_evidence"]
    prior = old["online_evidence"]
    changed, invalid = [], []
    bytes_before, bytes_after = 0, 0
    for i, (record, prompt, step, before, after) in enumerate(zip(
            archived, prompts, expected,
            prior["semantic_shadow"]["frames"], actual["semantic_shadow"]["frames"], strict=True), 1):
        assert before["prompt_sha256"] == record["prompt_sha256"]
        assert after["prompt_sha256"] == sha256(prompt.encode()).hexdigest()
        assert reverse_projection(prompt) == record["prompt"]
        after["prompt_sha256"] = before["prompt_sha256"]
        pre, post = len(record["prompt"].encode()), len(prompt.encode())
        bytes_before += pre
        bytes_after += post
        if post != pre:
            assert post < pre and '"shared_unknown_matrix":' in prompt
            changed.append(i)
        if step["action_type"] not in ("tool","internal","submit"):
            invalid.append(dict(turn=i, **invalid_shape(record)))
    # Every byte of the old requests, full online ledger, citation visibility,
    # intervention choices and native output recover. This is fixed-response
    # evidence about delivery, not about how a new model will react.
    require_equal("online_evidence", prior, actual)
    if "/performance/" in case:
        assert changed and min(changed) >= 3
    else:
        assert not changed
    return dict(case=case, fixed=len(prompts), changed=changed, invalid=invalid,
                before_bytes=bytes_before, after_bytes=bytes_after, saved_bytes=bytes_before-bytes_after,
                exact_native_and_automatic_receipts=True, exact_prompt_roundtrip=True,
                exact_actions_and_state=True, exact_visible_refs_and_citations=True,
                provider_calls=0, label_reads=0)


def main():
    archive.SEALED_SHA = SEALED
    with TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        original = archive.unpack(Path(sys.argv[1]),scratch,os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE"))
        plan = archive.read(original/"plan.json")
        assert plan["plan_id"] == PLAN and plan["code_revision"] == FROZEN
        assert plan["arms"] == list(archive.ARMS) and {r["case"] for r in plan["assignments"]} == CASES
        for case in sorted(CASES):
            baseline = original/case/"native_baseline"
            checks = [json.loads(s) for s in (baseline/"model.jsonl").read_text().splitlines()]
            for row,step in zip(checks,archive.read(baseline/"trace.json")["steps"],strict=True):
                assert row["prompt"] == step["prompt"]
                assert row["prompt_sha256"] == sha256(row["prompt"].encode()).hexdigest()
            result = run_case(scratch,original/case/"native_cdea",case,plan)
            print("MATRIX_REPLAY "+json.dumps(dict(result,baseline_sealed_prompts=len(checks))),flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        where = [(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("MATRIX_REPLAY_ERROR "+json.dumps(dict(kind=type(exc).__name__,where=where)))
