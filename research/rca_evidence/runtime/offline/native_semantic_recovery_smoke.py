"""Native integration: source-only never accepts; fresh context can recover
an undetermined comparison. Actual snapshot tools, controlled model responses.
"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from native_baseline import ROOT,native_module
from native_treatment import execute
from diagnostic_isolation_probe import metadata_canary,guarded_completion,verify_isolation
from performance_code_scope import listed_paths
from asrs_performance import alert_rows

def run(source_only,reconsider=False):
    case="boutique/codedefect/80" if source_only else "boutique/performance/1"
    category=case.split("/")[1]
    native=native_module(ROOT)
    with metadata_canary(ROOT/"benchmark"/case) as guard:
        registry=native.build_tool_registry(native.create_k8s_tools(str(ROOT/"benchmark"/case),
            system="boutique",fault_category=category))
        raw=registry["GetAlerts"]._run()
        if source_only:
            targets=[r["name"] for r in raw["alerts"] if r.get("type")=="Service"
                     and any(s.startswith("AVAILABILITY_MISSING [Data Loss]") for s in r["evidence"])]
        else:
            targets=[r["target"].removeprefix("app/") for r in alert_rows(str(raw))
                     if r.get("cpu_signal",{}).get("latency_increases")]
        assert len(targets)==1
        app=targets[0]
        paths=listed_paths(str(registry["ListCodeFiles"]._run(app_name=app)),app)
    assert not guard['label_read_attempts'] and not guard['canary_leaks'] and not guard['prompt_requests']
    cause="code_wrong_return" if source_only else "pod_cpu_overload"
    other=("code_busy_loop","code_missing_parameter") if source_only else ("pod_network_delay","service_protocol_mismatch")
    draft={"key_evidence_summary":"Controlled integration fixture, not a real semantic conclusion.",
           "top_3_predictions":[{"rank":i,"root_cause":c,"fault_object":"app/"+app}
                                for i,c in enumerate((cause,*other),1)]}
    steps=[("GetAlerts",{}),("GetAppYAML",{"app_name":app}),("ListCodeFiles",{"app_name":app})]
    steps.extend(("GetSourceCode",{"app_name":app,"file_path":path}) for path in paths)
    if source_only:
        steps.extend((n,{"namespace":"boutique","service_name":app}) for n in ("GetErrorLogs","GetRecentLogs"))
    if reconsider:
        from copy import deepcopy
        wrong=deepcopy(draft)
        wrong["top_3_predictions"][0]["root_cause"],wrong["top_3_predictions"][1]["root_cause"]=other[0],cause
        steps.extend([("Submit",wrong),("Submit",draft)])
    else:
        steps.append(("Submit",draft))
        if not source_only:
            steps.extend([("GetServiceDependencies",{"service_name":app}),("Submit",draft)])
    queue=iter(steps)
    diagnostics=[]
    semantic=[]
    numbered=[]
    def completion(**kw):
        prompt=kw["messages"][0]["content"]
        if kw.get("response_format"):
            packet=json.loads(prompt.rsplit("\n",1)[-1])
            if packet.get("schema")=="code_source_hypothesis_v1":
                assert source_only
                semantic.append(packet)
                src=packet["sources"][0]
                line=next(n for n,s in src["lines"] if s.strip())
                answer={"packet_id":packet["packet_id"],"verdict":"undetermined","selected_cause":None,
                        "effect_id":None,"effect_quote":None,"rationale":"Source hypothesis only; controlled fixture.",
                        "files":[{"ref":s["ref"],"status":"mechanism_indicated" if s["ref"]==src["ref"] else "no_specific_mechanism",
                                  "cause":cause if s["ref"]==src["ref"] else None,
                                  "line_start":line if s["ref"]==src["ref"] else None,
                                  "line_end":line if s["ref"]==src["ref"] else None,
                                  "reason":"Controlled fixture."} for s in packet["sources"]]}
            elif "packet_id" in packet:
                assert not source_only
                semantic.append(packet)
                answer={"packet_id":packet["packet_id"],"signal_ref":packet["signal"]["ref"],
                        "verdict":"undetermined" if len(semantic)==1 and not reconsider else "resource_pressure_more_supported",
                        "rationale":"Controlled wiring fixture.",
                        "files":[{"ref":s["ref"],"status":"no_specific_mechanism_identified","line_start":None,
                                  "line_end":None,"quote":None,"reason":"Controlled fixture."} for s in packet["sources"]]}
            else:
                assert not source_only
                numbered.append(packet)
                ids=[s["id"] for r in packet["observations"] if r["status"]=="observed" for s in r["spans"]]
                answer={"candidate_id":"C1","verdict":"supported","evidence_ids":ids[:3]}
            content=json.dumps(answer)
        else:
            diagnostics.append(prompt)
            action,args=next(queue)
            content="Thought: Controlled native integration.\nAction: "+action+"\nAction Input: "+json.dumps(args)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=10,completion_tokens=5,model_dump=lambda **_:{"prompt_tokens":10,"completion_tokens":5}),
            model="fixture",id="fixture")
    with TemporaryDirectory() as tmp:
        out=Path(tmp)/"arm"
        with metadata_canary(ROOT/"benchmark"/case) as guard:
            sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=guarded_completion(completion,guard))))
            with patch("snapshot_read_plan.snapshot_read_plan",side_effect=AssertionError("Unexpected ASRS-only CDEA selection")),\
                 patch("cdea.advice_decision",side_effect=AssertionError("Unexpected ASRS-only Advisor")):
                result=execute(ROOT,case,out,cdea=False,asrs=True,model="fixture",temperature=.6,qwen=True,sdk=sdk,
                    settings={"tools":30,"models":30,"diagnostic_tokens":550,"review_tokens":2048})
        verify_isolation(guard)
        events=json.loads((out/"reviews.json").read_text())
        ledger=json.loads((out/"ledger.json").read_text())
        assert all(e["step"]>0 for e in ledger)
        assert result["model_calls"]==len(diagnostics)+len(semantic)+len(numbered)
        if source_only:
            assert result["status"]=="abstain" and result["predictions"]==[]
            assert len(semantic)==1 and not numbered
            e=events[-1]
            assert e["source_only_hypothesis"]["native_acceptance_authorized"] is False
            assert e["semantic_stop_shadow"]["decision"]=="retain_native_abstention"
            assert not e.get("native_gate_before_semantic")
            print(json.dumps({"native_source_only_hypothesis":True,"status":"abstain","semantic_requests":1,
                              "numbered_requests":0,"automatic_reads":0,"live_model_requests":0}))
        elif reconsider:
            assert result["status"]=="accept" and len(semantic)==1 and len(numbered)==1
            assert events[0]["decision"]=="continue"
            offer=events[0]["competitive_revision"]
            assert offer["candidate"]==cause+"@app/"+app
            assert offer["native_acceptance_authorized"] is False
            assert events[0]["competitive_comparison"]["assessment"]["request_round"]<events[-1]["round"]+2
            assert not events[0]["review_attempts"]
            assert any("competitive_alternative" in prompt for prompt in diagnostics)
            assert events[-1]["performance_semantic_shadow"]["reused"] is True
            assert events[-1]["decision"]=="accept"
            print(json.dumps({"native_observed_alternative_reconsideration":True,"automatic_reads":0,
                              "semantic_requests":1,"numbered_requests":1,"live_model_requests":0}))
        else:
            assert result["status"]=="accept" and len(semantic)==2 and len(numbered)==1
            assert semantic[0]["packet_id"]!=semantic[1]["packet_id"]
            assert any(r["source"]=="GetServiceDependencies" for r in semantic[1]["optional_context"]["observations"])
            assert any(g["kind"]=="semantic_discrimination_context" and g["state"]=="reachable"
                       for g in events[0]["native_continuation"]["reachability"]["groups"])
            assert any("The CPU/source comparison is undetermined" in prompt for prompt in diagnostics)
            assert events[-1]["decision"]=="accept"
            print(json.dumps({"native_undetermined_recovery":True,"fresh_context_packet":True,
                              "semantic_requests":2,"numbered_requests":1,"automatic_reads":0,"live_model_requests":0}))
if __name__=="__main__":
    import sys
    if len(sys.argv)!=2 or sys.argv[1] not in {"source","context","reconsider"}:
        raise SystemExit("Specify source or context; each fixture requires its own process")
    run(sys.argv[1]=="source",reconsider=sys.argv[1]=="reconsider")
