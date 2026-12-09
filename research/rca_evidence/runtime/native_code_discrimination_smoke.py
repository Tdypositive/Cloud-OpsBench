"""Actual native loop: ASRS's one bounded effect-discrimination episode.

The exposed snapshot supplies the native observations. For the controlled
positive/empty contrast ONLY, the selected scoped log return is replaced
at the ToolExecutor boundary; this is a counterfactual integration fixture,
never a measured benchmark diagnosis. No labels or provider calls.
"""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from native_baseline import ROOT,native_module
from native_treatment import execute
from diagnostic_isolation_probe import metadata_canary,guarded_completion,verify_isolation
from evidence_ledger import EvidenceLedger
from asrs_code_defect import oom_source_inquiries
from observation_helpers import rows
from performance_code_scope import listed_paths
from asrs_obstacles import comparison_content

def main(positive):
    case="boutique/codedefect/91"
    ns="boutique"
    native=native_module(ROOT)
    with metadata_canary(ROOT/"benchmark"/case) as guard:
        registry=native.build_tool_registry(native.create_k8s_tools(str(ROOT/"benchmark"/case),
            system="boutique",fault_category="codedefect"))
        executor=native.ToolExecutor(registry)
        listing_args={"resource_type":"pods","namespace":ns,"name":""}
        raw=executor.execute("GetResources",listing_args)["observation"]
        eligible=[]
        for pod in rows(raw,["NAME","READY","STATUS"]):
            args={"resource_type":"pods","namespace":ns,"name":pod}
            result=executor.execute("DescribeResource",args)
            ledger=EvidenceLedger(ns)
            ledger.append(SimpleNamespace(step_id=1,action_name="DescribeResource",action_input=args,
                observation=result.get("observation"),error=result.get("error")))
            offers=oom_source_inquiries(ledger)
            if offers:
                eligible.append((args,offers[0][0]["arguments"]["app_name"]))
        assert len(eligible)==1
        pod_args,app=eligible[0]
        paths=listed_paths(executor.execute("ListCodeFiles",{"app_name":app})["observation"],app)
        assert paths and len(paths)>1
    assert not guard["label_read_attempts"] and not guard["canary_leaks"] and not guard["prompt_requests"]

    draft={"key_evidence_summary":"Controlled counterfactual integration fixture, not diagnosis accuracy.",
           "top_3_predictions":[{"rank":i,"root_cause":cause,"fault_object":"app/"+app}
             for i,cause in enumerate(("code_excessive_file_reads","code_memory_leak","container_memory_limit_too_low"),1)]}
    diagnostics,semantic,numbered,scoped_calls=[],[],[],[]
    marker="## Recorded CDEA automatic observations\n"
    def completion(**kw):
        prompt=kw["messages"][0]["content"]
        if kw.get("response_format"):
            packet=json.loads(prompt.rsplit("\n",1)[-1])
            if packet.get("schema")=="code_comparison_v2":
                semantic.append(packet)
                assert len(semantic)<= (2 if positive else 1)
                source=next(s for s in packet["sources"] if any(line.strip() for _,line in s["lines"]))
                index=next(i for i,line in source["lines"] if line.strip())
                cause=draft["top_3_predictions"][0]["root_cause"]
                second=len(semantic)==2
                effect=next((e for e in packet["effects"] if "controlled anomaly" in e["text"]),None)
                if second:
                    assert positive and effect and comparison_content(packet)!=comparison_content(semantic[0])
                answer={"packet_id":packet["packet_id"],"verdict":"code_more_supported" if second else "undetermined",
                        "selected_cause":cause if second else None,
                        "effect_id":effect["id"] if second else None,"effect_quote":effect["text"] if second else None,
                        "rationale":"Controlled wiring fixture, not measured semantic truth.",
                        "files":[{"ref":s["ref"],"status":"mechanism_indicated" if s["ref"]==source["ref"] else "no_specific_mechanism",
                                  "cause":cause if s["ref"]==source["ref"] else None,
                                  "line_start":index if s["ref"]==source["ref"] else None,
                                  "line_end":index if s["ref"]==source["ref"] else None,
                                  "reason":"Controlled fixture."} for s in packet["sources"]]}
            else:
                assert positive and len(semantic)==2
                numbered.append(packet)
                ids=[s["id"] for r in packet["observations"] if r["status"]=="observed" for s in r["spans"]]
                answer={"candidate_id":"C1","verdict":"supported","evidence_ids":ids[:3]}
            content=json.dumps(answer)
        else:
            diagnostics.append(prompt)
            if len(diagnostics)==1:
                tool,args="GetResources",listing_args
            elif len(diagnostics)==2:
                tool,args="DescribeResource",pod_args
            else:
                assert marker in prompt
                automatic=json.loads(prompt.rsplit(marker,1)[1])
                assert {r["arguments"]["file_path"] for r in automatic if r["tool"]=="GetSourceCode" and r["arguments"]["app_name"]==app}==set(paths)
                if len(diagnostics)>3:
                    assert positive and len(diagnostics)==4
                    assert "New observations require a fresh draft and review." in prompt
                    assert "controlled anomaly" in prompt
                tool,args="Submit",draft
            content="Thought: Controlled integration.\nAction: "+tool+"\nAction Input: "+json.dumps(args)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=10,completion_tokens=5,model_dump=lambda **_:
                {"prompt_tokens":10,"completion_tokens":5}),model="fixture",id="fixture")
    original=native.ToolExecutor.execute
    def controlled(self,tool,args):
        result=original(self,tool,args)
        if tool in {"GetErrorLogs","GetRecentLogs"} and args.get("namespace")==ns and args.get("service_name")==app:
            scoped_calls.append((tool,args))
            if tool=="GetErrorLogs":
                raw=json.dumps({"total_log_count":1,"total_errors":1,"patterns":[{"count":1,"sample":"controlled anomaly"}]}) if positive else "{}"
            else:
                raw=json.dumps([json.dumps({"level":"error","message":"controlled anomaly"})]) if positive else "[]"
            return dict(result,observation=raw,error=None)
        return result
    with TemporaryDirectory() as tmp:
        out=Path(tmp)/"arm"
        with metadata_canary(ROOT/"benchmark"/case) as guard:
            sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=guarded_completion(completion,guard))))
            with patch.object(native.ToolExecutor,"execute",controlled):
                result=execute(ROOT,case,out,cdea=True,asrs=True,settings={"tools":20,"models":20,
                    "diagnostic_tokens":2048,"review_tokens":2048},model="fixture",temperature=.6,qwen=True,sdk=sdk)
        verify_isolation(guard)
        events=json.loads((out/"reviews.json").read_text())
        ledger=json.loads((out/"ledger.json").read_text())
        trace=json.loads((out/"trace.json").read_text())
        first=events[0]
        if "semantic_discrimination_result" not in first:
            from asrs_obstacles import code_discrimination
            print(json.dumps({"native_code_discrimination_blocked":{
                "status":result["status"],"decision":first.get("decision"),
                "obstacle":first.get("diagnostic_obstacle"),"reachability":first.get("native_gap_reachability"),
                "plan_selected":(first.get("runtime_plan") or {}).get("selected") is not None,
                "discrimination_plan":(first.get("semantic_discrimination_plan") or {}).get("reason"),
                "discrimination_selected":(first.get("semantic_discrimination_plan") or {}).get("selected") is not None,
                "strict_followups":len(first.get("strict_followups",[])),
                "semantic_verdict":(first.get("performance_semantic_shadow") or {}).get("comparative_verdict"),
                "ledger_tools":[(e["step"],e["tool"],e["status"]) for e in ledger],
                "scope_log_calls":len(scoped_calls),"semantic_calls":len(semantic),
                "diagnostic_calls":len(diagnostics)}},sort_keys=True))
        assert first["diagnostic_obstacle"]["kind"]=="semantic_uncertainty"
        assert first["semantic_discrimination_result"]["material_packet_changed"] is positive
        assert first["semantic_discrimination_result"]["read_status"]=="read"
        directed=[r for r in first["strict_followups"]
                  if r.get("purpose")=="semantic_discrimination_input_not_causal_credit"]
        assert len(scoped_calls)==1 and len(directed)==1
        # The real fixture exercises the formerly blocking earlier read.
        assert first["strict_followups"][-1]==directed[0]
        assert len(first["strict_followups"])>=2
        assert all(r["status"]=="read" for r in first["strict_followups"])
        assert directed[0]["status"]=="read"
        assert not first["review_attempts"]
        assert result["model_calls"]==len(diagnostics)+len(semantic)+len(numbered)
        assert result["tools"]==len([e for e in ledger])
        # The archived hold hook records a rejected native Submit as
        # internal ReviewSubmission; counting final submit actions alone
        # undercounts actual model-generated submissions.
        submitted_steps=[s for s in trace["steps"] if s["action_type"]=="submit"
                         or (s["action_type"]=="internal" and s["action_name"]=="ReviewSubmission")]
        journal=[json.loads(line) for line in (out/"model.jsonl").read_text().splitlines()]
        # Archived diagnostic requests have no uniform request_kind tag.
        # Align every actual diagnostic prompt to its captured journal hash,
        # then parse its returned action and exact JSON. Review responses
        # cannot masquerade as a diagnostic submission.
        from hashlib import sha256
        diagnostic_rows=[r for r in journal if r.get("request_kind")!="performance_semantic_shadow"
                         and isinstance(r.get("text"),str) and r["text"].startswith("Thought: Controlled integration.\n")]
        assert len(diagnostic_rows)==len(diagnostics)
        assert [r["prompt_sha256"] for r in diagnostic_rows]==[sha256(q.encode()).hexdigest() for q in diagnostics]
        model_submits=[r for r in diagnostic_rows if "\nAction: Submit\n" in r["text"]]
        assert all(r["status"]=="received" and r["finish_reason"]=="stop"
                   and json.loads(r["text"].split("\nAction Input: ",1)[1])==draft
                   for r in model_submits)
        print(json.dumps({"native_discrimination_final_witness":{
            "status":result["status"],"actions":[(s["step_id"],s["action_type"],s["action_name"]) for s in trace["steps"]],
            "event_decisions":[e.get("decision") for e in events],"event_rounds":[e.get("round") for e in events],
            "model_generated_submit_count":len(model_submits),"semantic_requests":len(semantic),
            "numbered_requests":len(numbered),"diagnostic_requests":len(diagnostics)}},sort_keys=True))
        assert len(submitted_steps)==len(model_submits)==len(events)==(2 if positive else 1)
        assert [s["step_id"] for s in submitted_steps]==[e["round"] for e in events]
        assert result["status"]==("accept" if positive else "abstain")
        assert len(semantic)==(2 if positive else 1) and len(numbered)==int(positive)
        if positive:
            assert first["decision"]=="continue" and events[-1]["decision"]=="accept"
            assert result["predictions"]==draft["top_3_predictions"]
        else:
            assert not result["predictions"]
        from native_main_experiment import make_plan,arm_record,write_execution
        plan=make_plan(ROOT,[case],cohort_digest=None,model="fixture",temperature=.6,qwen=True,
             settings={"tools":20,"models":20,"diagnostic_tokens":2048,"review_tokens":2048},seed=1)
        write_execution(out,"native_cdea_asrs",plan,0,fixture=True)
        arm_record(out,case,"native_cdea_asrs",plan,allow_fixture=True)
        print(json.dumps({"native_code_discrimination":{"controlled_log_return": "positive" if positive else "empty",
               "actual_native_loop":True,"status":result["status"],"semantic_requests":len(semantic),
               "numbered_requests":len(numbered),"diagnostic_requests":len(diagnostics),"scoped_reads":len(scoped_calls),
               "material_packet_changed":positive,"synthetic_submit":False,"paid_model_calls":0,
               "counterfactual_fixture_not_benchmark_outcome":True}},sort_keys=True))

if __name__=="__main__":
    assert sys.argv[1] in {"positive","empty"}
    main(sys.argv[1]=="positive")
