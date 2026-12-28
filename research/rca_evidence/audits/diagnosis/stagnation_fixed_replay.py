"""Replay the completed, byte-verified pair using only fixed diagnostic replies."""
from contextlib import nullcontext, redirect_stdout
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from cdea_online_state import MARKER
from native_main_experiment import ROOT
from native_treatment import execute
import route_paid_readback as archive


SEALED_SHA = "94dad6bc4f81202fd96f3c23dfcc26b28dc6a1ab7d8c047484752070ad90bdbf"
PLAN_ID = "249fa654cb4ead07b9f3686c912f02cf995052cca7ed3f19e16f86bb45adda64"
REVISION = "c948df53bb29b5d779a59259ce2ca8e0a9124c04"


def run_case(directory, original, case, plan):
    old = archive.read(original/"result.json")
    archived = [json.loads(line) for line in (original/"model.jsonl").read_text().splitlines()]
    expected = archive.read(original/"trace.json")["steps"]
    assert len(archived) == len(expected) == old["model_calls"]
    assert all(row["prompt"] == step["prompt"]
               and sha256(row["prompt"].encode()).hexdigest() == row["prompt_sha256"]
               and row["status"] == "received" for row, step in zip(archived, expected, strict=True))
    def replay(suffix, legacy_global_yield_turns=()):
        prompts=[]
        def fixed_reply(**kwargs):
            row=archived[len(prompts)]
            assert kwargs["model"] == plan["model"] and kwargs["temperature"] == plan["temperature"]
            assert kwargs["max_tokens"] == plan["settings"]["diagnostic_tokens"]
            prompts.append(kwargs["messages"][0]["content"])
            return SimpleNamespace(id=row["response_id"], model=row["model"],
                choices=[SimpleNamespace(finish_reason=row["finish_reason"],
                                         message=SimpleNamespace(content=row["text"]))],
                usage=SimpleNamespace(model_dump=lambda **_: row["usage"]))

        # Change just the old scope-mask at the presentation boundary; do not
        # alter the planner, fixed replies, evidence ledger or native Agent.
        from cdea_online_state import OnlineLedger
        original_project=OnlineLedger.project
        masked=[]
        def legacy_project(ledger, acquisition, remaining_models, stalled, **kwargs):
            if kwargs.get("request_step") in legacy_global_yield_turns:
                if stalled:
                    masked.append(kwargs["request_step"])
                stalled=set()
            return original_project(ledger,acquisition,remaining_models,stalled,**kwargs)

        mode_patch=(patch.object(OnlineLedger,"project",legacy_project)
                    if legacy_global_yield_turns else nullcontext())
        sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fixed_reply)))
        output=directory/("replay"+suffix)/case
        with (directory/"native-output.private").open("a") as private, redirect_stdout(private), mode_patch:
            assert plan.get("stateful_cdea") is True
            result = execute(ROOT,case,output,cdea=True,asrs=False,settings=plan["settings"],
                      model=plan["model"],temperature=plan["temperature"],qwen=plan["qwen"],sdk=sdk,
                      shared_output_protocol=plan["shared_output_protocol"],stateful_cdea=True)
        assert result["status"]==old["status"] and result["predictions"]==old["predictions"]
        assert result["tools"]==old["tools"] and result["model_calls"]==old["model_calls"]==len(prompts)
        assert archive.read(original/"ledger.json")==archive.read(output/"ledger.json")
        def actions(steps):
            return [(f["action_type"],f["action_name"],f["action_input"],f["error"]) for f in steps]
        assert actions(expected)==actions(archive.read(output/"trace.json")["steps"])
        assert not archive.read(output/"reviews.json")
        return result,prompts,masked

    new,prompts,_=replay("")
    frames=new["online_evidence"]["frames"]
    old_frames=old["online_evidence"]["frames"]
    def mode_signature(frame):
        return frame["mode"],frame["options"],frame["conditional"]

    previous=[mode_signature(frame) for frame in old_frames]
    scoped=[mode_signature(frame) for frame in frames]
    assert len(previous)==len(scoped)==len(expected)
    changed=[i for i,(a,b) in enumerate(zip(previous,scoped,strict=True),1) if a!=b]
    changes=[]
    if changed:
        # A disagreement is allowed only if removing the scoped-yield behavior
        # alone restores the archive's complete, exact mode signature.
        assert "/performance/" in case
        interventions=new["online_evidence"]["interventions"]
        assert [row["request_step"] for row in interventions]==list(range(1,len(frames)+1))
        yielded={i for i in changed if interventions[i-1]["mode"]=="yield"}
        assert yielded==set(changed), "Projection diverged outside a yielded request"
        control,_,masked=replay("-legacy-yield-mask",yielded)
        assert masked==changed, "No continuing stalled scope to mask"
        assert control["online_evidence"]["interventions"]==interventions
        assert [mode_signature(f) for f in control["online_evidence"]["frames"]]==previous
        for i in changed:
            assert previous[i-1]==("monitor",None,None)
            frame=frames[i-1]
            state=json.JSONDecoder().raw_decode(frame["projection"][len(MARKER):])[0]
            assert state["unchanged_goals"] and frame["options"] is not None
            tier=interventions[i-1].get("tier")
            assert tier in {"verified","observation"}
            changes.append(dict(turn=i,previous=previous[i-1],current=scoped[i-1],
                                continued_stalled_goals=len(state["unchanged_goals"]),yield_tier=tier))
    print("SCOPED_YIELD_COMPARE "+json.dumps(dict(case=case,changes=changes,
        first_changed_turn=changed[0] if changed else None,
        counters_actions_receipts_predictions_unchanged=True,provider_requests=0)),flush=True)

    # A format reoffer is not a second full handoff, nor a retry dispatch.
    lifecycle=new["online_evidence"].get("handoff_lifecycle",{}).get("events",[])
    repair_ids=set()
    repair_turns=[]
    for i,(prompt,frame) in enumerate(zip(prompts,frames,strict=True),1):
        if not frame.get("synthesis_format_recovery"):
            continue
        assert i>1 and expected[i-2]["action_type"]=="invalid"
        assert not (expected[i-2].get("error") or "").startswith("ModelRunner error:")
        summary=json.JSONDecoder().raw_decode(frame["projection"][len(MARKER):])[0]
        retry=summary["synthesis_format_recovery"]["unresolved"]
        ids={key for row in retry for key in row["ids"]}
        assert ids and not repair_ids & ids
        assert all(set(row)=={"scope","basis_refs","gaps","ids"} for row in retry)
        assert ids<={e["id"] for e in lifecycle
                    if e["step"]==i-1 and e["state"]=="needs_format_recovery"}
        assert ids=={e["id"] for e in lifecycle if e["step"]==i and e["state"]=="format_recovery_sent"}
        assert frame["projection"] in prompt
        repair_ids.update(ids)
        repair_turns.append(i)

    reports = []
    for i,(prompt,frame) in enumerate(zip(prompts,frames,strict=True),1):
        assert frame["projection"] in prompt
        if frame["synthesis_handoff"]:
            assert frame["mode"] == "pause_unchanged" and frame["options"] == 0 and not frame["conditional"]
            packet = json.JSONDecoder().raw_decode(frame["projection"][len(MARKER):])[0]["synthesis_handoff"]
            reports.append((i, packet))
    direct_and_context_separated = False
    symmetric_turns = [i for i, prompt in enumerate(prompts,1)
                       if '"same_window_signals":' in prompt]
    if "/performance/" in case:
        direct_and_context_separated = any(
            row.get("capability_boundary", {}).get("context_only_for_these_discriminators", {}).get("GetRecentLogs") == "application_logs"
            and set(row["capability_boundary"]["unavailable_in_validated_planner"]) >=
                {"executed_request_path", "path_scoped_network_delay", "path_scoped_packet_loss_rate"}
            for _, packet in reports for row in packet["comparisons"])
        assert direct_and_context_separated
        assert symmetric_turns == [8]
        contrast, = [row["same_window_signals"] for turn, packet in reports if turn == 8
                     for row in packet["comparisons"] if "same_window_signals" in row]
        latency = contrast["service_latency_not_network_rtt"]
        retransmission = contrast["node_retransmission_not_loss_rate"]
        assert len(latency) == len({r["target"] for r in latency}) == 2
        assert {r["quantile"] for r in latency} == {"p50"}
        assert len(retransmission) == 1
        assert {r["ref"] for r in latency + retransmission} == {1}
        assert contrast["omitted"] == 0
        assert all(r["normal"] in prompts[7] and r["current"] in prompts[7]
                   for r in latency + retransmission)
        assert 0 < len(reports) < sum(f["mode"] == "pause_unchanged" for f in frames)
        assert any(x["unavailable_in_validated_planner"].get("executed_request_path")
                   == "no_validated_acquisition_path"
                   for _,packet in reports for x in packet["comparisons"]
                   if isinstance(x["unavailable_in_validated_planner"],dict))
    else:
        assert not reports and not symmetric_turns
        assert [i for i,prompt in enumerate(prompts,1) if '"selector_template_contrast":' in prompt] == [
            i for i,step in enumerate(expected,1) if '"selector_template_contrast":' in step["prompt"]] == [5]
    return dict(case=case,fixed_replies=len(prompts),same_receipts=True,
                same_actions=True,same_fixed_reply_predictions=True,
                same_window_signals=symmetric_turns,
                stalled_turns=sum(f["mode"]=="pause_unchanged" for f in frames),
                synthesis_handoff_turns=[turn for turn,_ in reports], short_format_recovery_turns=repair_turns,
                first_scoped_yield_change=changed[0] if changed else None,
                direct_and_context_separated=direct_and_context_separated,provider_requests=0)


def main():
    archive.SEALED_SHA = SEALED_SHA
    with TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        original = archive.unpack(Path(sys.argv[1]),scratch,os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE"))
        plan = archive.read(original/"plan.json")
        assert plan["plan_id"] == PLAN_ID and plan["code_revision"] == REVISION
        for assignment in plan["assignments"]:
            case = assignment["case"]
            result = run_case(scratch,original/case/"native_cdea",case,plan)
            print("SYNTHESIS_REPLAY "+json.dumps(result),flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        where = [(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("SYNTHESIS_REPLAY_ERROR "+json.dumps(dict(kind=type(exc).__name__,where=where)))
