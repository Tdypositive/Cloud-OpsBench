"""Offline four-arm test of actual native diagnostic requests and isolation."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import sys
import os
import shutil

from native_baseline import ROOT,execute as baseline,native_module
from native_treatment import execute as treatment
from experiment_execution import model_accounting


def main():
    mode=sys.argv[1]
    assert mode in {"baseline","cdea","asrs","combined"}
    cdea=mode in {"cdea","combined"}
    asrs=mode in {"asrs","combined"}
    case="boutique/performance/1"
    module=native_module(ROOT)
    # Use only actual native alert and displayed source listing to construct
    # the scripted actions; no process labels or case-specific algorithm rule.
    from asrs_performance import alert_rows
    from performance_code_scope import listed_paths
    from diagnostic_isolation_probe import metadata_canary,guarded_completion,verify_isolation
    with metadata_canary(ROOT/"benchmark"/case) as isolation:
        registry=module.build_tool_registry(module.create_k8s_tools(str(ROOT/"benchmark"/case),
            system="boutique",fault_category="performance"))
        targets=[r["target"] for r in alert_rows(str(registry["GetAlerts"]._run()))
                 if r.get("cpu_signal",{}).get("latency_increases")]
        assert len(targets)==1
        target=targets[0]
        app=target.removeprefix("app/")
        paths=listed_paths(str(registry["ListCodeFiles"]._run(app_name=app)),app)
    # Tool-only fixture discovery has no model request by construction.
    assert not isolation['label_read_attempts'] and not isolation['canary_leaks']
    draft={"key_evidence_summary":"Scripted integration fixture, not a measured diagnosis.",
           "top_3_predictions":[{"rank":i,"root_cause":cause,"fault_object":target}
             for i,cause in enumerate(("pod_cpu_overload","pod_network_delay","service_protocol_mismatch"),1)]}
    steps=[("GetAlerts",{}),("GetAppYAML",{"app_name":app}),("ListCodeFiles",{"app_name":app})]
    steps.extend(("GetSourceCode",{"app_name":app,"file_path":p}) for p in paths)
    steps.append(("Submit",draft))
    duplicate_fixture=os.environ.get("RCA_NATIVE_DUPLICATE_FIXTURE")=="1"
    if duplicate_fixture:
        assert paths
        steps.insert(4,steps[3])  # repeat the exact first observed source read
    continuation_fixture=os.environ.get("RCA_NATIVE_CONTINUATION_FIXTURE","")
    loop_fixture=os.environ.get("RCA_NATIVE_LOOP_FIXTURE")=="1"
    assert continuation_fixture in {"","resume","repeat"}
    assert not (continuation_fixture and (duplicate_fixture or loop_fixture))
    reference_steps=list(steps)
    if continuation_fixture:
        assert mode=="asrs"
        steps=steps[:3]+[("Submit",draft)]+(steps[3:] if continuation_fixture=="resume" else [("Submit",draft)])
    if loop_fixture:
        assert mode=="cdea" and not duplicate_fixture
        steps=steps[:4]+[steps[3]]*4+steps[4:]
    expected_status="abstain" if continuation_fixture=="repeat" else "accept"

    def scripted(actions):
        queue=iter(actions)
        calls=[]
        redrafted=False
        def completion(**kw):
            nonlocal redrafted
            prompt=kw["messages"][0]["content"]
            if kw.get("response_format"):
                assert asrs
                packet=json.loads(prompt.rsplit("\n",1)[-1])
                if "packet_id" in packet:
                    answer={"packet_id":packet["packet_id"],"signal_ref":packet["signal"]["ref"],
                            "verdict":"resource_pressure_more_supported",
                            "rationale":"Controlled comparative fixture.",
                            "files":[{"ref":s["ref"],"status":"no_specific_mechanism_identified",
                                     "line_start":None,"line_end":None,"quote":None,
                                     "reason":"Controlled fixture."} for s in packet["sources"]]}
                    kind="semantic"
                else:
                    ids=[s["id"] for r in packet["observations"] if r["status"]=="observed" for s in r["spans"]]
                    answer={"candidate_id":"C1","verdict":"supported","evidence_ids":ids[:3]}
                    kind="numbered"
                content=json.dumps(answer)
            else:
                action=next(queue,None)
                if action is None:
                    # A native combined-arm read can require a fresh draft.
                    # Allow exactly one explicit requested redraft, not a
                    # blind retry or a script that always submits.
                    if (mode!="combined" or redrafted
                            or "## ASRS diagnostic feedback" not in prompt
                            or "New observations require a fresh draft" not in prompt):
                        raise AssertionError("Unexpected diagnostic request after fixed prefix")
                    redrafted=True
                    action=("Submit",draft)
                action,args=action
                content="Thought: Scripted native integration.\nAction: "+action+"\nAction Input: "+json.dumps(args)
                kind="diagnostic"
            calls.append((kind,kw))
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason="stop")],
                usage=SimpleNamespace(prompt_tokens=10,completion_tokens=5,
                    model_dump=lambda **_:{"prompt_tokens":10,"completion_tokens":5}),
                model="fixture",id="fixture")
        return completion,calls
    with TemporaryDirectory(prefix="native-four-arm-") as tmp:
        root=Path(tmp)
        ref,ref_calls=scripted(reference_steps)
        with metadata_canary(ROOT/"benchmark"/case) as isolation:
            baseline(ROOT,case,root/"reference",model="fixture",temperature=0.6,steps=20,
                     diagnostic_tokens=550,qwen=True,endpoint="http://127.0.0.1:1",
                     secret="offline-fixture",fixture=guarded_completion(ref,isolation))
        verify_isolation(isolation)
        completion,calls=scripted(steps)
        out=root/"arm"
        with metadata_canary(ROOT/"benchmark"/case) as isolation:
            if mode=="baseline":
                result=baseline(ROOT,case,out,model="fixture",temperature=0.6,steps=20,
                     diagnostic_tokens=550,qwen=True,endpoint="http://127.0.0.1:1",
                     secret="offline-fixture",fixture=guarded_completion(completion,isolation))
            else:
                sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=guarded_completion(completion,isolation))))
                # Guard *actual* disabled acquisition interfaces, not only flags.
                from contextlib import ExitStack
                with ExitStack() as guards:
                    if not cdea:
                        guards.enter_context(patch("snapshot_read_plan.snapshot_read_plan",
                            side_effect=AssertionError("ASRS-only acquisition selector invoked")))
                        guards.enter_context(patch("cdea.advice_decision",
                            side_effect=AssertionError("ASRS-only Advisor invoked")))
                    result=treatment(ROOT,case,out,cdea=cdea,asrs=asrs,model="fixture",
                        temperature=0.6,qwen=True,sdk=sdk,
                        settings={"tools":20,"models":20,"diagnostic_tokens":550,"review_tokens":2048})
        verify_isolation(isolation)
        diagnostics=[kw for kind,kw in calls if kind=="diagnostic"]
        reference=[kw for kind,kw in ref_calls if kind=="diagnostic"]
        assert len(reference)==len(reference_steps)
        assert len(diagnostics) in ({len(steps),len(steps)+1} if mode=="combined" else {len(steps)})
        assert diagnostics[0]==reference[0],"First native diagnostic request differs"
        if not cdea:
            if continuation_fixture:
                assert diagnostics[:4]==reference[:4]
                assert "Evidence is not yet sufficient to stop." in diagnostics[4]["messages"][0]["content"]
            else:
                assert diagnostics==reference,"Acquisition-disabled diagnostic prompts changed"
        if result["status"]!=expected_status:
            events=json.loads((out/"reviews.json").read_text()) if (out/"reviews.json").is_file() else []
            journal=[json.loads(line) for line in (out/"model.jsonl").read_text().splitlines()]
            print(json.dumps({"native_main_failure":mode,"status":result["status"],
                "journal_statuses":[{"status":r.get("status"),"error_type":r.get("error_type")} for r in journal],
                "events":[{"decision":e.get("decision"),"reason":e.get("asrs_decision",{}).get("reason"),
                           "terminal":e.get("asrs_decision",{}).get("terminal_status"),
                           "asrs_error":e.get("asrs_error"),
                           "semantic_status":(e.get("performance_semantic_shadow") or {}).get("status"),
                           "followups":len(e.get("strict_followups",[]))} for e in events]}))
        assert result["status"]==expected_status, (mode,result["status"],expected_status)
        if duplicate_fixture or loop_fixture:
            native_trace=json.loads((out/"trace.json").read_text())
            reused=[s for s in native_trace["steps"] if s.get("action_name")=="ReuseObservation"]
            assert len(reused)==result.get("reused_native_attempts",0)
            if cdea:
                from native_receipt_reuse import verify_reuse
                ledger=json.loads((out/"ledger.json").read_text())
                receipts=json.loads((out/"observations.json").read_text())
                assert verify_reuse(native_trace,ledger,len(reused),cdea=True)==len(reused)
                # The CDEA planner may acquire an input before the script's
                # first explicit source read. Do not hard-code how many of
                # the script's requests become references. Require the
                # intended repeated request to use an actual original receipt.
                repeated=steps[3][1]
                same=[s for s in reused if s["action_input"]["requested_tool"]=="GetSourceCode"
                      and s["action_input"]["requested_arguments"]==repeated]
                assert len(same)>=(4 if loop_fixture else 1)
                for e in reused:
                    original=next(o for o in receipts if o["step"]==e["action_input"]["source_step"])
                    assert e["action_type"]=="internal"
                    assert original["observation"] not in e["observation"]
                    # Native observations are rendered as text; automatic ones
                    # are JSON-encoded and already hash-checked by verify_reuse.
                    if original["step"]>0:
                        assert original["observation"] in e["prompt"]
                print(json.dumps({"native_duplicate_receipt":mode,"reused":len(reused),
                    "native_source_reuses":sum(s["action_input"]["source_step"]>0 for s in reused),
                    "automatic_source_reuses":sum(s["action_input"]["source_step"]<0 for s in reused),
                    "raw_source_preserved":True,"duplicate_payload_removed":True}))
            else:
                assert not reused
            if loop_fixture:
                warned=[s for s in reused if s["action_input"].get("stagnation_warning")]
                assert warned
                assert native_trace["steps"][-1]["action_name"]=="Submit"
                assert native_trace["steps"][-1]["step_id"]>warned[0]["step_id"]
                assert result["predictions"]==draft["top_3_predictions"]
                assert not any(s.get("action_input",{}).get("loop_termination") for s in native_trace["steps"])
                print(json.dumps({"native_reuse_loop":"recovered_after_warning",
                    "reuse_attempts":len(reused),"warning_count":len(warned),
                    "subsequent_native_submit":True,"synthetic_submission":False}))
        assert result["model_calls"]==len(calls)
        assert result["cdea"]==cdea and result["asrs"]==asrs
        assert sum(k=="semantic" for k,_ in calls)==int(asrs and expected_status=="accept")
        assert sum(k=="numbered" for k,_ in calls)==int(asrs and expected_status=="accept")
        if mode!="baseline":
            ledger=json.loads((out/"ledger.json").read_text())
            events=json.loads((out/"reviews.json").read_text())
            advice=json.loads((out/"advice.json").read_text())
            assert bool(events)==asrs
            assert bool(advice)==cdea
            automatic=[e for e in ledger if e["step"]<0]
            if not cdea:
                assert not automatic
            else:
                assert result["tools"]==sum(e["step"]>0 for e in ledger)+len(automatic)
                assert len({e["step"] for e in automatic})==len(automatic)
                if automatic:
                    assert any("Recorded CDEA automatic observations" in kw["messages"][0]["content"]
                               for kw in diagnostics)
            assert sum(row.get("status")=="read" for row in advice)<=len(automatic)
            if asrs:
                assert events[-1]["decision"]==expected_status and not events[-1].get("asrs_error")
                if continuation_fixture:
                    assert len(events)==2 and events[0]["decision"]=="continue"
                    assert events[0]["native_continuation"]["scope"]=="model_directed_investigation_not_tool_selection"
                    assert events[0]["runtime_plan"]["selected"] is None
                    assert "native_continuation" not in events[-1]
                    print(json.dumps({"native_asrs_continuation":continuation_fixture,"outcome":expected_status,
                                      "continuations":1,"automatic_reads":0}))
        # Validate actual completed native traces through the same main
        # experiment result guard; offline fixtures cannot be scored as live.
        from native_main_experiment import make_plan,arm_record,write_execution,ARMS
        arm=ARMS[("baseline","cdea","asrs","combined").index(mode)]
        plan=make_plan(ROOT,[case],cohort_digest=None,model="fixture",temperature=0.6,
            qwen=True,settings={"tools":20,"models":20,"diagnostic_tokens":550,"review_tokens":2048},seed=1)
        write_execution(out,arm,plan,0,fixture=True)
        checked=arm_record(out,case,arm,plan,allow_fixture=True)
        assert checked["model_calls"]==result["model_calls"]
        try:
            arm_record(out,case,arm,plan)
        except ValueError:
            pass
        else:
            raise AssertionError("Offline fixture admitted as a paid experiment result")
        retained=None if duplicate_fixture or continuation_fixture or loop_fixture else os.environ.get("RCA_NATIVE_OFFLINE_FIXTURE_ROOT")
        if retained:
            from native_main_experiment import arm_path,write,read
            target=Path(retained).resolve()
            target.mkdir(parents=True,exist_ok=True,mode=0o700)
            if (target/"plan.json").exists():
                assert read(target/"plan.json")==plan
            else:
                write(target/"plan.json",plan)
            shutil.copytree(out,arm_path(target,case,arm))
        print(json.dumps({"native_main_arm":mode,"cdea":cdea,"asrs":asrs,"status":result["status"],
            "first_prompt_equal":True,"all_diagnostic_requests_equal":diagnostics==reference,
            "diagnostic_calls":len(diagnostics),"semantic_calls":sum(k=="semantic" for k,_ in calls),
            "numbered_calls":sum(k=="numbered" for k,_ in calls),"charged_tools":result["tools"],
            "live_model_requests":0}))


if __name__=="__main__":
    main()
