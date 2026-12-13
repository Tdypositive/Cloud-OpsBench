"""Counterfactual ASRS path on sealed real CDEA replies; no new provider calls."""
from contextlib import redirect_stdout
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from native_treatment import execute
from overnight_prefix_probe import ROOT, SETTINGS, install_denials, read
from overnight_pair_readback import emit
import route_paid_readback as archive

FROZEN="4e80fcd239660b6fe147efd6ea630b2bd2fefe6e"
PLAN="e0c3eb1bbfc2d18a564d27914bbf0fa0142c07e2c8ee74ebd6afe65ec29c4a59"
SEALED="89638b30f804546a69a5832c4d448ebaf82d460309e7cc143a65bd165f322b95"
CASES=["boutique/admission/12","boutique/admission/41"]


def paired(out,case,journal,asrs):
    used=[]
    blocked=[]
    def recorded(**kwargs):
        assert kwargs.get("model")=="qwen3.8-flash" and kwargs["temperature"]==0.0
        payload=kwargs["messages"][0]["content"]
        output_ceiling=kwargs.get("max_tokens",kwargs.get("max_completion_tokens"))
        idx=len(used)
        if idx<len(journal) and output_ceiling==4096 and payload==journal[idx]["prompt"]:
            row=journal[idx]
            assert not blocked
            assert row["status"]=="received" and row["prompt_sha256"]==sha256(payload.encode()).hexdigest()
            used.append(idx)
            return NS(id=row["response_id"],model=row["model"],usage=NS(model_dump=lambda **_:row["usage"]),
                choices=[NS(finish_reason=row["finish_reason"],message=NS(content=row["text"]))])
        blocked.append(dict(archive_prefix_replies=idx,kind="review" if output_ceiling==16384 else "diagnostic",
            planned_output_max=output_ceiling,reason=("new_after_frozen_last_reply" if idx==len(journal)
                                                     else "different_from_frozen_prompt")))
        raise RuntimeError("Counterfactual stops before an unseen request; no provider.")
    sdk=NS(chat=NS(completions=NS(create=recorded)))
    with (out.parent/"worker.private").open("a") as f,redirect_stdout(f):
        execute(ROOT,case,out,cdea=True,asrs=asrs,settings=SETTINGS,model="qwen3.8-flash",
                  temperature=0.0,qwen=False,sdk=sdk,stateful_cdea=True,shared_output_protocol=True,
                  best_effort=asrs,adaptive_review=asrs,joint_review=asrs,bounded_code_review=asrs,
                  selective_review=asrs)
    result=read(out/"result.json")
    events=read(out/"reviews.json")
    return result,events,used,blocked


def assess(tmp,root,case):
    original=root/case/"native_cdea"
    writer=read(original/"result.json")
    rows=[json.loads(line) for line in (original/"model.jsonl").read_text().splitlines()]
    trace=read(original/"trace.json")["steps"]
    assert len(rows)==len(trace)==writer["model_calls"] and not writer["asrs"]
    for row,step in zip(rows,trace,strict=True):
        assert row["prompt"]==step["prompt"] and row["prompt_sha256"]==sha256(step["prompt"].encode()).hexdigest()
    base,empty,used,blocked=paired(tmp/"old",case,rows,False)
    assert len(used)==len(rows) and not blocked and not empty
    assert writer["predictions"]==base["predictions"] and writer["status"]==base["status"]
    assert read(original/"ledger.json")==read(tmp/"old"/"ledger.json")
    joined,events,used,blocked=paired(tmp/"joint",case,rows,True)
    # Never feed a recorded response whose prompt differs. Missing dynamic
    # responses after the branch point are not failed real ASRS reviews.
    assert len(blocked)<=1
    safe=[]
    for event in events:
        decision=event.get("asrs_decision") or {}
        failure=event.get("review_execution_failure") or {}
        safe.append(dict(decision=event.get("decision"),qualification=event.get("verification"),
            followup_receipts=len(event.get("strict_followups",[])),phase=event.get("review_phase"),
            review_model_round=failure.get("request_round"),terminal=decision.get("terminal_status"),
            gate_cause=decision.get("reason")))
    emit("ASRS_REAL_PREFIX",case=case, archived_diagnostic_replies=len(rows), exact_recovery_cdea=True,
        identical_prompts_before_branch=len(used),full_native_submit_prefix=len(used)==len(rows) and bool(events),
        differing_request_boundary=blocked[0] if blocked else None, decisions=safe,
        resolved_without_new_provider_call=not blocked,
        accept_state_without_boundary=(None if blocked else joined["status"]),
        preserved_same_submission=(None if blocked else writer["predictions"]==joined["predictions"]),
        provider_requests=0,label_reads=0,score="not_computed",new_review_adoption="not_tested")


def main(path):
    install_denials(ROOT)
    archive.SEALED_SHA=SEALED
    with TemporaryDirectory() as directory:
        tmp=Path(directory)
        root=archive.unpack(path,tmp,os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE"))
        plan=read(root/"plan.json")
        assert plan["plan_id"]==PLAN and plan["code_revision"]==FROZEN
        assert plan["arms"]==list(archive.ARMS) and sorted(r["case"] for r in plan["assignments"])==CASES
        for i,case in enumerate(CASES):
            probe=tmp/("probe"+str(i))
            probe.mkdir(mode=0o700)
            assess(probe,root,case)


if __name__=="__main__":
    try:
        main(Path(sys.argv[1]))
    except Exception as exc:
        import traceback
        where=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("JOINT_REAL_PREFIX_ERROR "+type(exc).__name__+" "+str(where))
