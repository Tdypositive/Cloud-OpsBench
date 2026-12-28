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
    diagnostic_tokens=int(os.environ.get("RCA_NATIVE_FIXTURE_DIAGNOSTIC_TOKENS","550"))
    review_tokens=int(os.environ.get("RCA_NATIVE_FIXTURE_REVIEW_TOKENS","2048"))
    temperature=float(os.environ.get("RCA_NATIVE_FIXTURE_TEMPERATURE","0.6"))
    qwen=os.environ.get("RCA_NATIVE_FIXTURE_QWEN","1")=="1"
    fixture_model=os.environ.get("RCA_NATIVE_FIXTURE_MODEL","fixture")
    review_failure=os.environ.get("RCA_NATIVE_REVIEW_FAILURE_FIXTURE","")
    assert review_failure in {"","length","invalid"}
    assert diagnostic_tokens>0 and review_tokens>0
    protocol_override=os.environ.get("RCA_TEST_SHARED_OUTPUT_PROTOCOL")
    shared_protocol=protocol_override!="0"
    protocol_kwargs={} if protocol_override is None else {"shared_output_protocol":shared_protocol}
    mode=sys.argv[1]
    selective=os.environ.get("RCA_NATIVE_SELECTIVE_FIXTURE")=="1"
    online=os.environ.get("RCA_NATIVE_STATE_FIXTURE")=="1"
    subset_plan=os.environ.get("RCA_NATIVE_TWO_ARM_FIXTURE")=="1"
    semantic_fixture=os.environ.get("RCA_NATIVE_SEMANTIC_PROPOSAL_FIXTURE")=="1"
    if semantic_fixture:
        assert online and mode in ("cdea","combined")
    if subset_plan and mode not in ("cdea","combined"):
        raise ValueError("Two-arm fixture requires CDEA or combined mode")
    adaptive_plan=os.environ.get("RCA_NATIVE_ADAPTIVE_ASRS_FIXTURE")=="1" or subset_plan or selective
    ranked_plan=os.environ.get("RCA_NATIVE_RANKED_ASRS_FIXTURE")=="1" or adaptive_plan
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
        alert_raw=str(registry["GetAlerts"]._run())
        targets=[r["target"] for r in alert_rows(alert_raw)
                 if r.get("cpu_signal",{}).get("latency_increases")]
        assert len(targets)==1
        target=targets[0]
        app=target.removeprefix("app/")
        paths=listed_paths(str(registry["ListCodeFiles"]._run(app_name=app)),app)
    # Tool-only fixture discovery has no model request by construction.
    assert not isolation['label_read_attempts'] and not isolation['canary_leaks']
    code_fixture=os.environ.get("RCA_NATIVE_CODE_FIXTURE")=="1"
    skill_fixture=os.environ.get("RCA_NATIVE_SKILL_FIXTURE")=="1"
    stall_fixture=os.environ.get("RCA_NATIVE_STALL_ACQUISITION_FIXTURE")=="1"
    if stall_fixture:
        assert mode=="cdea" and not skill_fixture and not code_fixture
    repair_fixture=os.environ.get("RCA_NATIVE_CODE_REPAIR_FIXTURE")=="1"
    cross_fixture=os.environ.get("RCA_NATIVE_CROSS_FAMILY_FIXTURE")=="1"
    if repair_fixture or cross_fixture:
        assert code_fixture and mode=="asrs" and not (repair_fixture and cross_fixture)
    if code_fixture:
        assert asrs
    if skill_fixture:
        assert mode=="cdea" and not code_fixture
    causes=("code_busy_loop","code_artificial_delay","code_memory_leak") if code_fixture else ("pod_cpu_overload","pod_network_delay","service_protocol_mismatch")
    draft={"key_evidence_summary":"Scripted integration fixture, not a measured diagnosis.",
           "top_3_predictions":[{"rank":i,"root_cause":cause,"fault_object":target}
             for i,cause in enumerate(causes,1)]}
    steps=[("GetAlerts",{}),("GetAppYAML",{"app_name":app}),("ListCodeFiles",{"app_name":app})]
    steps.extend(("GetSourceCode",{"app_name":app,"file_path":p}) for p in paths)
    steps.append(("Submit",draft))
    duplicate_fixture=os.environ.get("RCA_NATIVE_DUPLICATE_FIXTURE")=="1"
    if duplicate_fixture:
        assert paths
        steps.insert(4,steps[3])  # repeat the exact first observed source read
    continuation_fixture=os.environ.get("RCA_NATIVE_CONTINUATION_FIXTURE","")
    loop_fixture=os.environ.get("RCA_NATIVE_LOOP_FIXTURE")=="1"
    assert continuation_fixture in {"","resume","repeat","format"}
    assert not (continuation_fixture and (duplicate_fixture or loop_fixture))
    if skill_fixture or stall_fixture:
        skills=module.SymptomDagRegistry.load(module.PROJECT_ROOT/"harness"/"skills"/"boutique",expected_system="boutique")
        ids=sorted(x["symptom_id"] for x in skills.catalog())
        assert len(ids)>=2
        cycle=[("SelectSymptom",{"symptom_id":name}) for name in (ids[0],ids[1],ids[0])]
        steps=steps[:3]+cycle+steps[3:] if stall_fixture else cycle+steps
    if repair_fixture:
        from copy import deepcopy
        wrong=deepcopy(draft)
        wrong["top_3_predictions"][0]["root_cause"]=causes[1]
        wrong["top_3_predictions"][1]["root_cause"]=causes[0]
        steps[-1]=("Submit",wrong)
    if cross_fixture:
        from copy import deepcopy
        wrong=deepcopy(draft)
        wrong["top_3_predictions"][0]["root_cause"]="pod_cpu_overload"
        steps[-1]=("Submit",wrong)
    reference_steps=list(steps)
    if repair_fixture or cross_fixture:
        steps.append(("Submit",draft))
    if continuation_fixture:
        assert mode=="asrs"
        steps=steps[:3]+[("Submit",draft)]+(steps[3:] if continuation_fixture in {"resume","format"} else [("Submit",draft)])
        if continuation_fixture=="format":
            steps[4:4]=[("__invalid_missing__",{}),("__invalid_json__",{})]
    if loop_fixture:
        assert mode=="cdea" and not duplicate_fixture
        steps=steps[:4]+[steps[3]]*4+steps[4:]
    expected_status="abstain" if continuation_fixture=="repeat" else "accept"

    def scripted(actions,*,semantic=False):
        queue=iter(actions)
        calls=[]
        redrafted=False
        def completion(**kw):
            nonlocal redrafted
            prompt=kw["messages"][0]["content"]
            if kw.get("response_format"):
                assert asrs
                packet=json.loads(prompt.rsplit("\n",1)[-1])
                if packet.get("schema")=="code_comparison_v2":
                    assert code_fixture
                    # Controlled comparator response solely for wiring and
                    # provenance tests, never a semantic correctness claim.
                    source=next(s for s in packet["sources"] if any(line.strip() for _,line in s["lines"]))
                    index=next(i for i,line in source["lines"] if line.strip())
                    effect=next(e for e in packet["effects"] if e["effect_eligible"])
                    answer={"packet_id":packet["packet_id"],"verdict":"code_more_supported","selected_cause":causes[0],
                            "effect_id":effect["id"],"effect_quote":effect["text"],
                            "rationale":"Controlled wiring fixture only.",
                            "files":[{"ref":s["ref"],"status":"mechanism_indicated" if s["ref"]==source["ref"] else "no_specific_mechanism",
                                      "cause":causes[0] if s["ref"]==source["ref"] else None,
                                      "line_start":index if s["ref"]==source["ref"] else None,
                                      "line_end":index if s["ref"]==source["ref"] else None,
                                      "reason":"Controlled wiring fixture only."} for s in packet["sources"]]}
                    if selective:
                        for f in answer["files"]:
                            if f["status"]=="no_specific_mechanism":
                                f["reason"]=""
                    kind="semantic"
                elif "packet_id" in packet:
                    answer={"packet_id":packet["packet_id"],"signal_ref":packet["signal"]["ref"],
                            "verdict":"resource_pressure_more_supported",
                            "rationale":"Controlled comparative fixture.",
                            "files":[{"ref":s["ref"],"status":"no_specific_mechanism_identified",
                                     "line_start":None,"line_end":None,"quote":None,
                                     "reason":"Controlled fixture."} for s in packet["sources"]]}
                    if cross_fixture:
                        source=next(s for s in packet["sources"] if any(line.strip() for line in s["text"].splitlines()))
                        index=next(i for i,line in enumerate(source["text"].splitlines(),1) if line.strip())
                        answer["verdict"]="code_mechanism_indicated"
                        next(f for f in answer["files"] if f["ref"]==source["ref"]).update(
                            status="code_mechanism_indicated",line_start=index,line_end=index,
                            quote=source["text"].splitlines()[index-1],reason="Controlled wiring fixture.")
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
                if semantic and sum(k=="diagnostic" for k,_ in calls)==1:
                    from semantic_fact_proposals import MARKER
                    quote=next(line for line in alert_raw.splitlines() if line.strip() and alert_raw.count(line)==1)
                    assert quote in prompt
                    rows=[dict(object=target,mechanism=causes[0],interpretation="fixture only",condition="M",direction="supports",citations=[dict(ref=ref,quote=quote)]) for ref in (1,999)]
                    if os.environ.get("RCA_NATIVE_TERMINAL_SIDECAR_FIXTURE")=="1":
                        content+="\n"+MARKER+json.dumps(rows)
                    else:
                        content=content.replace("\nAction:","\n"+MARKER+json.dumps(rows)+"\nAction:",1)
                if action=="__invalid_missing__":
                    content="I need further source inspection."
                elif action=="__invalid_json__":
                    content="Thought: inspect evidence.\nAction: GetSourceCode\nAction Input: {"
                kind="diagnostic"
            calls.append((kind,kw))
            finish="stop"
            if kind=="semantic" and review_failure:
                content="" if review_failure=="length" else "{}"
                finish="length" if review_failure=="length" else "stop"
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason=finish)],
                usage=SimpleNamespace(prompt_tokens=10,completion_tokens=5,
                    model_dump=lambda **_:{"prompt_tokens":10,"completion_tokens":5}),
                model=fixture_model,id="fixture")
        return completion,calls
    with TemporaryDirectory(prefix="native-four-arm-") as tmp:
        root=Path(tmp)
        ref,ref_calls=scripted(reference_steps)
        with metadata_canary(ROOT/"benchmark"/case) as isolation:
            baseline(ROOT,case,root/"reference",model=fixture_model,temperature=temperature,steps=20,
                     diagnostic_tokens=diagnostic_tokens,qwen=qwen,endpoint="http://127.0.0.1:1",
                     secret="offline-fixture",fixture=guarded_completion(ref,isolation),**protocol_kwargs)
        verify_isolation(isolation)
        completion,calls=scripted(steps,semantic=semantic_fixture)
        out=root/"arm"
        with metadata_canary(ROOT/"benchmark"/case) as isolation:
            if mode=="baseline":
                result=baseline(ROOT,case,out,model=fixture_model,temperature=temperature,steps=20,
                     diagnostic_tokens=diagnostic_tokens,qwen=qwen,endpoint="http://127.0.0.1:1",
                     secret="offline-fixture",fixture=guarded_completion(completion,isolation),**protocol_kwargs)
            else:
                sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=guarded_completion(completion,isolation))))
                # Guard *actual* disabled acquisition interfaces, not only flags.
                from contextlib import ExitStack
                with ExitStack() as guards:
                    if stall_fixture:
                        # Suppress only ordinary receipt-triggered acquisitions in this
                        # controlled fixture. Real recovery planning, tool dispatch,
                        # ledger append and prompt delivery remain unmocked.
                        guards.enter_context(patch("native_cdea_acquisition.NativeCDEA.advance",return_value=None))
                        # Isolate the stall entry from the separate receipt-
                        # reuse continuation entry. Both are independently
                        # covered by actual native integration fixtures.
                        guards.enter_context(patch("native_cdea_acquisition.NativeCDEA.advance_reused_comparison",return_value=None))
                    if not cdea:
                        guards.enter_context(patch("snapshot_read_plan.snapshot_read_plan",
                            side_effect=AssertionError("ASRS-only acquisition selector invoked")))
                        guards.enter_context(patch("cdea.advice_decision",
                            side_effect=AssertionError("ASRS-only Advisor invoked")))
                    result=treatment(ROOT,case,out,cdea=cdea,asrs=asrs,model=fixture_model,
                        temperature=temperature,qwen=qwen,sdk=sdk,
                        settings={"tools":20,"models":20,"diagnostic_tokens":diagnostic_tokens,"review_tokens":review_tokens},
                        best_effort=ranked_plan and asrs,adaptive_review=adaptive_plan and asrs,
                        joint_review=(selective or subset_plan) and asrs,bounded_code_review=(selective or subset_plan) and asrs,selective_review=selective and asrs,
                        focused_cdea=subset_plan and cdea,stateful_cdea=online,**protocol_kwargs)
        verify_isolation(isolation)
        diagnostics=[kw for kind,kw in calls if kind=="diagnostic"]
        reference=[kw for kind,kw in ref_calls if kind=="diagnostic"]
        assert len(reference)==len(reference_steps)
        assert all(kw.get("max_tokens")==diagnostic_tokens for kw in diagnostics+reference)
        assert all(kw.get("temperature")==temperature for _,kw in calls+ref_calls)
        for kind,kw in calls+ref_calls:
            explicit=qwen
            if explicit:
                assert kw.get("extra_body",{}).get("enable_thinking") is False
            else:
                assert "enable_thinking" not in kw and "enable_thinking" not in (kw.get("extra_body") or {})
        review_caps=[kw.get("max_completion_tokens",kw.get("max_tokens")) for kind,kw in calls if kind!="diagnostic"]
        assert all(type(cap) is int and 0<cap<=review_tokens for cap in review_caps)
        print(json.dumps({"native_request_configuration":{"temperature":temperature,"thinking_parameter":"explicit_false" if qwen else "omitted",
            "diagnostic_cap":diagnostic_tokens,"review_ceiling":review_tokens,"actual_review_caps":review_caps,"review_thinking_parameter":"explicit_false" if qwen else "omitted",
            "arm":mode,"verified":True},"live_model_requests":0}))
        print(json.dumps({"native_diagnostic_token_cap_verified":diagnostic_tokens,"arm":mode,"diagnostic_requests":len(diagnostics),"live_model_requests":0}))
        if review_failure:
            assert asrs and result["status"]=="format_incomplete" and not result["predictions"],result
            events=json.loads((out/"reviews.json").read_text())
            assert events[-1]["review_execution_failure"]["outcome"]=="format_incomplete"
            assert events[-1]["asrs_decision"]["terminal_status"]=="review_execution_failed"
            assert sum(k=="semantic" for k,_ in calls)==1
            assert not any(k=="numbered" for k,_ in calls)
            assert diagnostics[0]==reference[0]
            from native_main_experiment import make_plan,write_execution,arm_record
            from asrs_draft_score import terminal_draft
            plan=make_plan(ROOT,[case],cohort_digest=None,model=fixture_model,temperature=temperature,
                qwen=qwen,settings={"tools":20,"models":20,"diagnostic_tokens":diagnostic_tokens,"review_tokens":review_tokens},
                seed=20261209,shared_output_protocol=shared_protocol,ranked_asrs=ranked_plan,adaptive_asrs=adaptive_plan,selective_asrs=selective)
            arm="native_cdea_asrs" if cdea else "native_asrs"
            write_execution(out,arm,plan,0,fixture=True)
            checked=arm_record(out,case,arm,plan,allow_fixture=True)
            assert checked["status"]=="format_incomplete"
            assert terminal_draft(result,events)==(None,"nonterminal_or_budget_status")
            print(json.dumps({"review_failure_fixture":review_failure,"arm":mode,
                "status":result["status"],"semantic_requests":1,"numbered_requests":0,
                "first_diagnostic_equal":True,"no_acceptance":True,"live_model_requests":0}))
            return
        assert len(diagnostics) in ({len(steps),len(steps)+1} if mode=="combined" else {len(steps)})
        assert diagnostics[0]==reference[0],"First native diagnostic request differs"
        from shared_output_protocol import REMINDER,AUTO_MARKER
        for kw in diagnostics+reference:
            prompt=kw["messages"][0]["content"]
            assert prompt.count(REMINDER)==int(shared_protocol)
            if shared_protocol and AUTO_MARKER in prompt:
                prefix,tail=prompt.rsplit(AUTO_MARKER,1)
                assert prefix.endswith(REMINDER) and isinstance(json.loads(tail),list)
        assert all(REMINDER not in kw["messages"][0]["content"] for kind,kw in calls if kind!="diagnostic")
        print(json.dumps({"shared_output_protocol":shared_protocol,"arm":mode,
            "all_diagnostic_requests_verified":True,"review_request_format_reminder_absent":True,
            "first_request_equal":True,"live_model_requests":0}))
        if not cdea:
            if continuation_fixture:
                assert diagnostics[:4]==reference[:4]
                assert "Evidence is not yet sufficient to stop." in diagnostics[4]["messages"][0]["content"]
            elif cross_fixture:
                assert diagnostics[:-1]==reference
                assert "A bounded comparison indicates a competing fault family." in diagnostics[-1]["messages"][0]["content"]
            elif repair_fixture:
                assert diagnostics[:-1]==reference
                assert "A candidate-blind source/effect comparison favors a different code mechanism." in diagnostics[-1]["messages"][0]["content"]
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
        if skill_fixture:
            from native_progress import MARKER
            assert all(MARKER not in kw["messages"][0]["content"] for kw in reference)
            assert MARKER in diagnostics[3]["messages"][0]["content"]
            assert result["status"]=="accept" and result["predictions"]==draft["top_3_predictions"]
            assert MARKER not in diagnostics[4]["messages"][0]["content"]
            # A new immutable-receipt loop may occur after the old skill
            # cycle has ended. Its warning must be newly scoped, not a
            # persistent warning about the earlier skill selection.
            assert all("Symptom selection has returned" not in kw["messages"][0]["content"] for kw in diagnostics[4:])
            print(json.dumps({"native_skill_cycle":"warning_then_normal_investigation","baseline_unchanged":True,
                              "synthetic_submit":False,"live_model_requests":0}))
        if stall_fixture:
            from native_progress import MARKER
            advice=json.loads((out/"advice.json").read_text())
            recovery=[a for a in advice if a.get("trigger")=="investigation_stall" and a["status"]=="read"]
            assert len(recovery)==1
            ledger=json.loads((out/"ledger.json").read_text())
            automatic=[r for r in ledger if r["step"]<0 and r["status"]=="observed"]
            assert len(automatic)==len(paths)
            assert all(r["tool"]=="GetSourceCode" for r in automatic)
            assert {r["args"]["file_path"] for r in automatic}==set(paths)
            assert sum(a.get("trigger")=="selected_comparison_batch_continuation" and a["status"]=="read" for a in advice)==len(paths)-1
            prompt=diagnostics[6]["messages"][0]["content"]
            assert MARKER in prompt and "A scoped CDEA recovery read was attempted" in prompt
            receipts=json.loads((out/"observations.json").read_text())
            section=json.loads(prompt.rsplit("## Recorded CDEA automatic observations\n",1)[1])
            for entry in automatic:
                raw=next(r for r in receipts if r["step"]==entry["step"])
                assert any(x["ref"]==raw["step"] and x["observation"]==raw["observation"] for x in section)
            assert result["predictions"]==draft["top_3_predictions"]
            assert all(MARKER not in kw["messages"][0]["content"] for kw in reference)
            print(json.dumps({"native_stall_acquisition":True,"actual_observed_receipt":True,
                              "receipt_in_next_prompt":True,"recovery_reads":1,"completed_comparison_reads":len(automatic),"live_model_requests":0}))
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
        assert sum(k=="semantic" for k,_ in calls)==int(asrs and expected_status=="accept")+int(cross_fixture)
        assert sum(k=="numbered" for k,_ in calls)==int(asrs and expected_status=="accept" and not selective)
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
                if code_fixture:
                    from code_semantic_review import QUALIFICATION
                    assert events[-1]["verification"]==QUALIFICATION
                    assert events[-1]["native_gate_before_semantic"]["decision"]=="abstain"
                    assert events[-1]["performance_semantic_shadow"]["review_domain"]=="code_defect"
                if cross_fixture:
                    assert len(events)==2 and events[0]["decision"]=="continue"
                    assert events[0]["cross_family_redraft"]["reconsider_family"]=="application_code_defect"
                    assert events[0]["cross_family_redraft"]["native_acceptance_authorized"] is False
                    assert not events[0]["review_attempts"] and not automatic
                    assert result["predictions"]==draft["top_3_predictions"]
                    print(json.dumps({"native_cross_family_redraft":True,"fresh_numbered_review":True,
                                      "semantic_requests":2,"automatic_reads":0,"live_model_requests":0}))
                if repair_fixture:
                    assert len(events)==2 and events[0]["decision"]=="continue"
                    assert events[0]["semantic_redraft"]["candidate"]==causes[0]+"@"+target
                    assert events[0]["semantic_redraft"]["native_acceptance_authorized"] is False
                    assert not events[0]["review_attempts"]
                    assert events[-1]["performance_semantic_shadow"]["reused"] is True
                    assert result["predictions"]==draft["top_3_predictions"]
                    print(json.dumps({"native_code_candidate_redraft":True,"fresh_numbered_review":True,
                                      "semantic_requests":1,"automatic_reads":0,"live_model_requests":0}))
                if continuation_fixture:
                    assert len(events)==2 and events[0]["decision"]=="continue"
                    assert events[0]["native_continuation"]["scope"]=="model_directed_investigation_not_tool_selection"
                    assert events[0]["runtime_plan"]["selected"] is None
                    assert "native_continuation" not in events[-1]
                    if continuation_fixture=="format":
                        from native_feedback import MARKER,FORMAT_MARKER
                        native_trace=json.loads((out/"trace.json").read_text())
                        assert len([s for s in native_trace["steps"] if s["action_type"]=="invalid"])==2
                        for kw in diagnostics[5:7]:
                            assert MARKER in kw["messages"][0]["content"] and FORMAT_MARKER in kw["messages"][0]["content"]
                        assert all(MARKER in kw["messages"][0]["content"] for kw in diagnostics[5:])
                        assert all(FORMAT_MARKER not in kw["messages"][0]["content"] for kw in diagnostics[7:])
                        assert result["tools"]==len(paths)+3
                        print(json.dumps({"native_asrs_format_recovery":True,"invalid_actions":2,
                            "persistent_obligations":True,"automatic_reads":0,"live_model_requests":0}))
                    print(json.dumps({"native_asrs_continuation":continuation_fixture,"outcome":expected_status,
                                      "continuations":1,"automatic_reads":0}))
        # Validate actual completed native traces through the same main
        # experiment result guard; offline fixtures cannot be scored as live.
        from native_main_experiment import make_plan,arm_record,write_execution,ARMS
        arm=ARMS[("baseline","cdea","asrs","combined").index(mode)]
        plan=make_plan(ROOT,[case],cohort_digest=None,model=fixture_model,temperature=temperature,
            qwen=qwen,settings={"tools":20,"models":20,"diagnostic_tokens":diagnostic_tokens,"review_tokens":review_tokens},seed=1,
            ranked_asrs=ranked_plan,adaptive_asrs=adaptive_plan,joint_asrs=subset_plan,bounded_asrs=subset_plan,
            selective_asrs=selective,stateful_cdea=online,focused_cdea=subset_plan,selected_arms=(ARMS[1],ARMS[3]) if subset_plan else None,**protocol_kwargs)
        write_execution(out,arm,plan,0,fixture=True)
        checked=arm_record(out,case,arm,plan,allow_fixture=True)
        assert checked["model_calls"]==result["model_calls"]
        if online:
            assert checked["cdea_policy_version"]=="online_evidence_v1"
            audit=result["online_evidence"]
            assert audit["frames"][0]["projection"]==""
            assert any(f["projection"] for f in audit["frames"])
            assert any(a["origin"]=="cdea" for a in audit["state"]["A"])
            effects={a["ref"]:a["effect"] for a in audit["state"]["A"]}
            assert all(e["receipt"]==ref for ref,e in effects.items())
            records=json.loads((out/"advice.json").read_text())
            for rec in records:
                receipt=(rec.get("read") or {}).get("receipt")
                if receipt:
                    assert rec["actual_diagnostic_effect"]["effect"]==effects[receipt["step"]]
            interventions=audit["interventions"]
            assert len(interventions)==len(diagnostics)==len(audit["semantic_use"])
            assert all(i["tool_calls_before"]==i["tool_calls_after"] for i in interventions if i["mode"]=="yield")
            assert all(i["request_step"]==k for k,i in enumerate(interventions,1))
            assert all(i["tier"] in {"none","observation","semantic","verified"} for i in interventions)
            assert all(not (a["mode"]=="yield" and b["mode"]=="yield" and b["tier"]!="verified")
                       for a,b in zip(interventions,interventions[1:]))
            shadow=audit["semantic_shadow"]
            assert len(shadow["frames"])==len(diagnostics)
            assert not shadow["decision_authority"] and not shadow["frames"][0]["visible_refs"]
            from semantic_fact_state import PROMPT_MARKER
            assert PROMPT_MARKER not in diagnostics[0]["messages"][0]["content"]
            assert any(PROMPT_MARKER in k["messages"][0]["content"] for k in diagnostics[1:])
            assert all(f["prompt_sha256"]==__import__("hashlib").sha256(k["messages"][0]["content"].encode()).hexdigest() for f,k in zip(shadow["frames"],diagnostics,strict=True))
            if semantic_fixture:
                f=shadow["frames"][1]
                assert f["proposal_block_present"] and len(f["proposals"])==1 and f["rejected"]==["unbound_citation"]
                assert f["terminal_sidecar_recovered"]==(os.environ.get("RCA_NATIVE_TERMINAL_SIDECAR_FIXTURE")=="1")
                assert all(i["tier"]!="semantic" for i in interventions)
                assert next(iter(shadow["candidates"].values()))["verdicts"]["M"]=="unknown"
                sem=audit["state"]["semantic"]
                assert sem["historical_proposals"]==1 and not sem["decision_authority"]
                assert sem["active_proposals"]+len(sem["quarantined"])==1
                assert all(h["verdicts"]["M"]=="unknown" for h in sem["H_proposed"].values())
                for h in sem["H_proposed"].values():
                    assert h["canonical_status"]=="mapped"
                    identity=h["canonical_identity"]
                    assert audit["state"]["V"][identity]=={k:v["verdict"] for k,v in h["independent_conditions"].items()}
                    assert all(e["semantic_entailment"]=="unverified" for e in h["edges"])
                assert len(audit["semantic_updates"])==len(diagnostics)
                assert any("semantic_candidate_updates" in k["messages"][0]["content"] for k in diagnostics[2:])
                print(json.dumps({"semantic_shadow_native":mode,"bound_proposals":1,"rejected_future_refs":1,"extra_model_requests":0}))
            print(json.dumps({"online_native":mode,"frames":len(audit["frames"]),"receipts":len(audit["state"]["A"])}))
        if selective and asrs:
            assert events[-1]["selective_stop"]["reason"]=="reuse_validated_comparison"
            assert not events[-1]["review_attempts"]
            before=(out/"reviews.json").read_bytes()
            broken=json.loads(before)
            broken[-1]["selective_stop"]["packet_id"]="stale"
            (out/"reviews.json").write_text(json.dumps(broken))
            try:
                arm_record(out,case,arm,plan,allow_fixture=True)
            except ValueError:
                pass
            else:
                raise AssertionError("Changed comparison admitted")
            finally:
                (out/"reviews.json").write_bytes(before)
        policy=("selective_observable_v1" if selective else "bounded_observable_v1" if subset_plan else "adaptive_observable_v1" if adaptive_plan else "ranked_observable_v1") if ranked_plan and asrs else None
        if subset_plan:
            assert checked["cdea_policy_version"]==result["cdea_policy_version"]=="focused_progress_v1"
        assert checked.get("asrs_policy_version")==policy
        assert result.get("asrs_policy_version")==policy
        try:
            arm_record(out,case,arm,plan)
        except ValueError:
            pass
        else:
            raise AssertionError("Offline fixture admitted as a paid experiment result")
        if code_fixture:
            # The original code response is verified against the actual
            # source/effect packet by arm_record. Alter one recorded quote
            # and require the same guard to reject it, then restore bytes.
            journal=out/"model.jsonl"
            original=journal.read_bytes()
            data=[json.loads(line) for line in original.decode().splitlines()]
            sem=next(row for row in reversed(data) if row.get("request_kind")=="performance_semantic_shadow")
            response=json.loads(sem["text"])
            response["effect_quote"]="not an observed effect in this fixture"
            sem["text"]=json.dumps(response)
            journal.write_text("".join(json.dumps(row)+"\n" for row in data))
            try:
                arm_record(out,case,arm,plan,allow_fixture=True)
            except ValueError:
                pass
            else:
                raise AssertionError("Fabricated effect quote admitted")
            finally:
                journal.write_bytes(original)
            data=[json.loads(line) for line in original.decode().splitlines()]
            sem=next(row for row in reversed(data) if row.get("request_kind")=="performance_semantic_shadow")
            response=json.loads(sem["text"])
            next(x for x in response["files"] if x["status"]=="mechanism_indicated")["line_end"]=99999999
            sem["text"]=json.dumps(response)
            journal.write_text("".join(json.dumps(row)+"\n" for row in data))
            try:
                arm_record(out,case,arm,plan,allow_fixture=True)
            except ValueError:
                pass
            else:
                raise AssertionError("Unobserved source line ID admitted")
            finally:
                journal.write_bytes(original)
            print(json.dumps({"native_code_review":mode,"qualified":True,"actual_receipts":True,
                              "program_assigned_source_ids":True,"foreign_source_id_rejected":True,
                              "fabricated_effect_rejected":True,"scripted_not_semantic_truth":True,"live_model_requests":0}))
        retained=None if duplicate_fixture or continuation_fixture or loop_fixture or skill_fixture or code_fixture or stall_fixture else os.environ.get("RCA_NATIVE_OFFLINE_FIXTURE_ROOT")
        if retained:
            from native_main_experiment import arm_path,write,read
            target=Path(retained).resolve()
            target.mkdir(parents=True,exist_ok=True,mode=0o700)
            if (target/"plan.json").exists():
                assert read(target/"plan.json")==plan
            else:
                write(target/"plan.json",plan)
            shutil.copytree(out,arm_path(target,case,arm))
        print(json.dumps({"native_main_arm":mode,"cdea":cdea,"asrs":asrs,"ranked_plan":ranked_plan,"adaptive_plan":adaptive_plan,"policy":policy,"status":result["status"],
            "first_prompt_equal":True,"all_diagnostic_requests_equal":diagnostics==reference,
            "diagnostic_calls":len(diagnostics),"semantic_calls":sum(k=="semantic" for k,_ in calls),
            "numbered_calls":sum(k=="numbered" for k,_ in calls),"charged_tools":result["tools"],
            "live_model_requests":0}))


if __name__=="__main__":
    main()
