"""Actual native harness/ToolExecutor integration; controlled model only.

The case is an exposed regression fixture, not a runtime rule. The app
and pod are discovered through public tool observations, never labels.
No semantic correctness claim is made by the acquisition-only Submit.
"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from native_baseline import ROOT,native_module
from native_treatment import execute
from diagnostic_isolation_probe import metadata_canary,guarded_completion,verify_isolation
from evidence_ledger import EvidenceLedger
from asrs_code_defect import oom_source_inquiries
from observation_helpers import rows
from performance_code_scope import listed_paths
from native_receipt_reuse import verify_reuse


def main():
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
    prompts=[]
    submitted=False
    marker="## Recorded CDEA automatic observations\n"
    def completion(**kw):
        nonlocal submitted
        assert not kw.get("response_format")
        prompt=kw["messages"][0]["content"]
        prompts.append(prompt)
        assert kw["max_tokens"]==2048
        if len(prompts)==1:
            tool,args="GetResources",listing_args
        elif len(prompts)==2:
            tool,args="DescribeResource",pod_args
        else:
            assert marker in prompt
            automatic=json.loads(prompt.rsplit(marker,1)[1])
            source=[r for r in automatic if r["tool"]=="GetSourceCode" and r["arguments"]["app_name"]==app]
            if len(source)==len(paths):
                assert {r["arguments"]["file_path"] for r in source}==set(paths)
                assert "## CDEA evidence receipt index" in prompt
                index=json.loads(prompt.split("## CDEA evidence receipt index\n",1)[1]
                    .split("\n",1)[1].split("\n\n",1)[0])
                target=next(r for r in index["applications"] if r["app"]==app)
                assert target["source_status"]=="all_listed_sources_observed"
                assert target["observed_files"]==len(paths)
                assert any(r.get("kind")=="scoped_container_oom" for r in target["positive_effects"])
                alerts=[r for r in automatic if r["tool"]=="GetAlerts"]
                assert len(alerts)==1
                assert any(r["ref"]==alerts[0]["ref"] for r in target["positive_effects"])
                assert not any(r.get("compatible_code_causes") for r in target["positive_effects"]
                               if r.get("kind")=="scoped_container_oom")
                # The CDEA-only arm must preserve native Submit semantics.
                # These are controlled hypotheses, not a measured result.
                tool,args="Submit",{"key_evidence_summary":"Controlled receipt-delivery fixture only.",
                    "top_3_predictions":[{"rank":i,"root_cause":cause,"fault_object":"app/"+app}
                    for i,cause in enumerate(("code_memory_leak","code_busy_loop","container_memory_limit_too_low"),1)]}
                submitted=True
            else:
                last=automatic[-1]
                assert last["tool"] in {"ListCodeFiles","GetSourceCode"} and last["arguments"]["app_name"]==app
                tool,args=last["tool"],last["arguments"]
        content="Thought: controlled comparison integration.\nAction: "+tool+"\nAction Input: "+json.dumps(args)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=10,completion_tokens=5,model_dump=lambda **_:{"prompt_tokens":10,"completion_tokens":5}),
            model="fixture",id="fixture")
    with TemporaryDirectory() as tmp:
        out=Path(tmp)/"arm"
        with metadata_canary(ROOT/"benchmark"/case) as guard:
            sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=guarded_completion(completion,guard))))
            result=execute(ROOT,case,out,cdea=True,asrs=False,settings={"tools":20,"models":20,
                "diagnostic_tokens":2048,"review_tokens":2048},model="fixture",temperature=.6,qwen=True,sdk=sdk)
        verify_isolation(guard)
        ledger=json.loads((out/"ledger.json").read_text())
        trace=json.loads((out/"trace.json").read_text())
        advice=json.loads((out/"advice.json").read_text())
        reads=[r for r in advice if r["status"]=="read"]
        assert submitted and result["status"]=="accept"
        assert json.loads((out/"reviews.json").read_text())==[]
        assert len(reads)==len(paths)+2
        assert reads[0]["read"]["action"]["tool"]=="ListCodeFiles"
        assert all(r["trigger"]=="selected_comparison_batch_continuation" for r in reads[1:-1])
        assert reads[-1]["trigger"]=="missing_independent_effect_channel"
        assert reads[-1]["read"]["action"]["tool"]=="GetAlerts"
        assert not any(r.get("trigger")=="investigation_stall" for r in advice)
        assert result["tools"]==len(paths)+4
        assert result["model_calls"]==len(prompts)
        assert len(prompts)==3 and verify_reuse(trace,ledger,0,cdea=True)==0
        # The historical engine binds restored imports to a temporary
        # workspace for the process lifetime. Reopen in a fresh process,
        # not after the native execution has removed its workspace.
        import subprocess
        import sys
        effect_path=Path(tmp)/"acquisition-effect.json"
        subprocess.run([sys.executable,str(Path(__file__).with_name("acquisition_effect_audit.py")),
            "--root",str(ROOT),"--run",str(out),"--out",str(effect_path)],check=True)
        effect=json.loads(effect_path.read_text(encoding="utf-8"))
        assert effect["cdea_read_attempts"]==len(reads)
        assert effect["usable_observations"]==len(reads)
        assert effect["live_model_requests"]==0
        assert effect["usable_reads_with_source_input_progress"]==len(paths)+1
        assert effect["displayed_source_batches_completed"]==1
        assert effect["new_displayed_files"]==len(paths)
        print(json.dumps({"native_comparison_effect_audit":{k:v for k,v in effect.items() if k!="reads"}}))
        print(json.dumps({"native_comparison_batch_without_model_reread":True,"source_files":len(paths),
            "automatic_reads":len(reads),"reused_receipts":0,"stall_triggers":0,
            "missing_effect_channel_reads":1,"effect_receipt_visible":True,
            "actual_tool_calls":result["tools"],"live_model_requests":0,
            "semantic_correctness_claimed":False}))

if __name__=="__main__":
    main()
