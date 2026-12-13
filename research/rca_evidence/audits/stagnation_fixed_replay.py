"""Replay the completed, byte-verified pair using only fixed diagnostic replies."""
from contextlib import redirect_stdout
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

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
    frames = new["online_evidence"]["frames"]
    old_frames = old["online_evidence"]["frames"]
    assert [(f["mode"],f["options"],f["conditional"]) for f in frames] == [
           (f["mode"],f["options"],f["conditional"]) for f in old_frames]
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
                synthesis_handoff_turns=[turn for turn,_ in reports],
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
