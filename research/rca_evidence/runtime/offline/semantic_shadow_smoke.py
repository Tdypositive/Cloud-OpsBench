"""No-provider native dispatch test for the opt-in semantic shadow."""
from contextlib import nullcontext
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from adapters import REPO, engine
from asrs import snapshot_hooks
from asrs_performance import alert_rows
from diagnostic_isolation_probe import metadata_canary, guarded_completion, verify_isolation
from experiment_execution import model_accounting
from performance_code_scope import listed_paths
from semantic_shadow import semantic_shadow


def main():
    case = "boutique/performance/1"
    with TemporaryDirectory(prefix="semantic-native-") as tmp, engine(REPO) as runtime:
        import quota_online
        from tools.cloudops import build_tool_registry, create_k8s_tools
        case_path = REPO / "benchmark" / case
        with metadata_canary(case_path) as isolation:
            registry = build_tool_registry(create_k8s_tools(str(case_path),system="boutique",fault_category="performance"))
            rows = alert_rows(str(registry["GetAlerts"]._run()))
            matches = [r["target"] for r in rows if r.get("cpu_signal",{}).get("latency_increases")]
            assert len(matches) == 1, "Fixture must have a unique application alert"
            target = matches[0]
            app = target.removeprefix("app/")
            paths = listed_paths(str(registry["ListCodeFiles"]._run(app_name=app)), app)
            assert paths and len(paths) == 2, "Fixture source scope changed"
            assert not isolation["label_read_attempts"]
        draft = {"key_evidence_summary":"Scripted observed CPU and latency comparison fixture.",
                 "top_3_predictions":[{"rank":i,"fault_object":target,"root_cause":cause}
                    for i,cause in enumerate(("pod_cpu_overload","pod_network_delay","service_protocol_mismatch"),1)]}
        steps = [("GetAlerts",{}),("GetAppYAML",{"app_name":app}),
                 ("ListCodeFiles",{"app_name":app})]
        steps += [("GetSourceCode",{"app_name":app,"file_path":name}) for name in paths]
        steps += [("Submit",draft)]
        for mode in ("disabled","enabled","exhausted","partial","no_listing","disabled_partial","tool_exhausted","incomplete_assessment","resource_supported","active_supported","active_rejected","active_undetermined","active_review_budget","asrs_only_incomplete","asrs_only_supported"):
            scripted = steps
            if mode in {"partial","disabled_partial","tool_exhausted","asrs_only_incomplete"}:
                scripted = steps[:-2] + steps[-1:]
            elif mode == "no_listing":
                scripted = steps[:2] + steps[-1:]
            should_review = mode in {"enabled","partial","no_listing","incomplete_assessment","resource_supported","active_supported","active_rejected","active_undetermined","active_review_budget","asrs_only_supported"}
            queue = iter(scripted)
            calls = []
            def completion(**kwargs):
                prompt = kwargs["messages"][0]["content"]
                if kwargs.get("response_format"):
                    assert should_review
                    packet = json.loads(prompt.rsplit("\n",1)[-1])
                    if "packet_id" not in packet:
                        assert mode in {"active_supported","active_rejected","asrs_only_supported"}
                        ids=[span["id"] for row in packet["observations"] if row["status"]=="observed"
                             for span in row["spans"]]
                        assert ids
                        answer={"candidate_id":"C1","verdict":"supported" if mode in {"active_supported","asrs_only_supported"} else "unknown",
                                "evidence_ids":ids[:3] if mode in {"active_supported","asrs_only_supported"} else []}
                        calls.append("numbered")
                        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)),
                            finish_reason="stop")],usage=SimpleNamespace(model_dump=lambda **_:{"prompt_tokens":10,
                            "completion_tokens":5}),model="local-fixture",id="fixture")
                    assert packet["app"] == app and len(packet["sources"]) == len(paths)
                    assert "root_cause" not in packet and "rank" not in packet
                    answer = {"packet_id":packet["packet_id"],"verdict":"undetermined",
                              "signal_ref":packet["signal"]["ref"],
                              "rationale":"The fixture does not establish causal direction.",
                              "files":[{"ref":source["ref"],"status":"unknown","line_start":None,
                                        "line_end":None,"quote":None,"reason":"Controlled unknown assessment."}
                                       for source in packet["sources"]]}
                    if mode=="incomplete_assessment":
                        source=packet["sources"][0]
                        index,quote=next((i,line) for i,line in enumerate(source["text"].splitlines(),1) if line.strip())
                        answer["files"]=[dict(answer["files"][0],status="code_mechanism_indicated",
                            line_start=index,line_end=index,quote=quote,reason="Scripted quotation binding fixture only.")]
                        answer["verdict"]="code_mechanism_indicated"
                    if mode in {"resource_supported","active_supported","active_rejected","active_review_budget","asrs_only_supported"}:
                        answer["verdict"]="resource_pressure_more_supported"
                        for row in answer["files"]:
                            row["status"]="no_specific_mechanism_identified"
                    content = json.dumps(answer)
                    calls.append("semantic")
                else:
                    action, args = next(queue)
                    content = f"Thought: Fixed observed-source fixture.\nAction: {action}\nAction Input: {json.dumps(args)}"
                    calls.append("diagnostic")
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),
                    finish_reason="stop")],usage=SimpleNamespace(model_dump=lambda **_:{"prompt_tokens":10,
                    "completion_tokens":5}),model="local-fixture",id="fixture")
            dest = Path(tmp)/mode
            tool_limit = len(scripted)-1 if mode=="tool_exhausted" else len(steps)-1
            model_limit = len(scripted) if mode=="exhausted" else len(steps)+3
            if mode=="active_review_budget":
                model_limit=len(scripted)+1
            settings = runtime.kernel.r.Settings(tools=tool_limit,models=model_limit,
                                                 review_tokens=2048,acquisition="cdea")
            with metadata_canary(case_path) as isolation:
                sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
                    create=guarded_completion(completion,isolation))))
                agent_only=mode.startswith("asrs_only_")
                # A prohibited call to the CDEA/Direct Fill snapshot selector
                # must fail this runtime test, even if it would select no read.
                planning_guard=(patch("snapshot_read_plan.snapshot_read_plan",
                    side_effect=AssertionError("ASRS-only selected acquisition"))
                    if agent_only else nullcontext())
                with (semantic_shadow() if mode not in {"disabled","disabled_partial"} else nullcontext()), planning_guard:
                    result = runtime.kernel.dispatch(case,dest,settings,sdk,
                                  snapshot_hooks(runtime,observable=True,
                                    semantic_assisted=mode.startswith("active_") or agent_only,
                                    automatic_acquisition=not agent_only),quota_online.QuotaContext)
                verify_isolation(isolation)
            events = json.loads((dest/"reviews.json").read_text(encoding="utf-8"))
            event = events[-1]
            shadow = event.get("performance_semantic_shadow")
            gate = event["asrs_decision"]
            account = model_accounting(dest/"model.jsonl")
            should_accept=mode in {"active_supported","asrs_only_supported"}
            assert (result["status"]=="accept")==should_accept and bool(result["predictions"])==should_accept, (mode,result["status"])
            assert gate["conditions"]["pod_cpu_overload@"+target] == dict(B="supported",M="unknown",L="unknown",X="unknown")
            assert account["requests"] == result["model_calls"] == len(calls)
            assert account["total_tokens"] == 15*len(calls)
            print(json.dumps({"native_shadow_diagnostic":mode,"status":result["status"],"calls":calls,
                "shadow":shadow,"review_phase":event.get("review_phase"),"asrs_error":event.get("asrs_error"),
                "readiness":[d.get("semantic_review_readiness") for d in event.get("asrs_conditions",[]) if d.get("validator")=="snapshot_performance_context"]}))
            assert calls.count("semantic") == int(should_review)
            reads = event["strict_followups"]
            expected_tools = ([("ListCodeFiles",None),*[("GetSourceCode",name) for name in paths]]
                              if mode=="no_listing" else [("GetSourceCode",paths[-1])] if mode=="partial" else [])
            actual_tools = [(r["action"]["tool"],r["action"]["arguments"].get("file_path")) for r in reads]
            assert sorted(actual_tools) == sorted(expected_tools), (mode,actual_tools)
            assert all(r["status"]=="read" for r in reads)
            assert result["tools"] == len(scripted)-1+len(expected_tools)
            assert calls.count("diagnostic")==len(scripted)
            if mode=="asrs_only_incomplete":
                assert not event.get("asrs_error") and not reads
                assert shadow["status"]=="displayed_source_scope_incomplete"
                assert event["acquisition_control"]=="native_agent_only"
                assert all(p["selected"] is None for p in event["runtime_plans"])
            elif mode=="incomplete_assessment":
                assert shadow["status"]=="semantic_review_invalid_response"
                assert "comparative_verdict" not in shadow and not shadow["native_acceptance_authorized"]
                partial=shadow["local_source_evidence"]
                assert len(partial["code_indications"])==1 and len(partial["unreviewed_source_refs"])==1
                assert partial["source_read_gap"] is False
                assert not reads
            elif mode in {"active_supported","active_rejected","active_review_budget","asrs_only_supported"}:
                qualification=event["semantic_stop_shadow"]
                assert shadow["comparative_verdict"]=="resource_pressure_more_supported"
                assert not qualification["native_acceptance_authorized"]
                if mode=="active_review_budget":
                    assert qualification["decision"]=="retain_native_abstention"
                    assert "fresh_review_budget_unavailable" in qualification["reasons"]
                    assert calls.count("numbered")==0
                else:
                    assert qualification["decision"]=="eligible_for_experimental_review"
                    assert calls.count("numbered")==1
                    assert event["native_gate_before_semantic"]["decision"]=="abstain"
                    assert gate["decision"]==("accept" if should_accept else "abstain")
                    assert gate["qualification"]=="observable_semantic_comparison_not_global_exclusion"
            elif mode=="resource_supported":
                assert shadow["comparative_verdict"]=="resource_pressure_more_supported"
                qualification=event["semantic_stop_shadow"]
                assert qualification["packet_qualification"]["qualified"]
                assert not qualification["native_acceptance_authorized"]
                assert qualification["decision"] in {"eligible_for_experimental_review","retain_native_abstention"}
                print(json.dumps({"experimental_semantic_stop":qualification}))
            elif should_review:
                assert shadow["comparative_verdict"]=="undetermined" and not shadow["native_acceptance_authorized"]
                assert shadow["reviewed_source_count"]==len(paths)
            elif mode=="exhausted":
                assert shadow["status"]=="semantic_review_budget_exhausted"
            elif mode=="tool_exhausted":
                assert shadow["status"]=="displayed_source_scope_incomplete"
            else:
                assert shadow is None
            if mode.startswith("asrs_only_"):
                assert not event.get("asrs_error") and not reads
                assert event["acquisition_control"]=="native_agent_only"
            if mode.startswith("active_") or mode=="resource_supported":
                # Exercise the actual report guard on a completed native trace.
                from run_development import arm_record
                mode_name="assisted" if mode.startswith("active_") else "shadow"
                (dest/"execution.json").write_text(json.dumps({"semantic_mode":mode_name,
                    "ranking_mode":"quality","elapsed_seconds":0}),encoding="utf-8")
                checked=arm_record(dest,"cdea_semantic_"+mode_name,case)
                assert checked["status"]==result["status"]
                if should_accept:
                    # A shadow arm must never obtain credit for active stopping.
                    try:
                        arm_record(dest,"cdea_semantic_shadow",case)
                    except ValueError:
                        pass
                    else:
                        raise AssertionError("Active trace accepted as shadow control")
            print(json.dumps({"native_semantic_shadow":mode,"status":result["status"],
                              "model_calls":result["model_calls"],"semantic_calls":calls.count("semantic"),
                              "tokens":account["total_tokens"],"automatic_source_reads":len(reads),"live_model_requests":0}))


if __name__ == "__main__":
    main()
