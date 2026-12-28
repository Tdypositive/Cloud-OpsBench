"""No-provider parity test: original native run_case versus baseline adapter."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from native_baseline import ROOT, execute, native_module
from experiment_execution import model_accounting


def main():
    diagnostic_tokens=int(os.environ.get("RCA_NATIVE_FIXTURE_DIAGNOSTIC_TOKENS","550"))
    assert diagnostic_tokens>0
    case="boutique/performance/1"
    system,category,name=case.split("/")
    with TemporaryDirectory(prefix="native-baseline-parity-") as tmp:
        base=Path(tmp)
        module=native_module(ROOT)
        draft={"key_evidence_summary":"Fixed parity fixture, not an accuracy assertion.",
               "top_3_predictions":[{"rank":i,"root_cause":cause,"fault_object":"app/fixture"}
                                    for i,cause in enumerate(("pod_cpu_overload","pod_network_delay","service_protocol_mismatch"),1)]}
        actions=[("GetAlerts",{}),("Submit",draft)]
        def scripted():
            queue=iter(actions)
            calls=[]
            def completion(**kwargs):
                action,args=next(queue)
                text="Thought: Controlled parity fixture.\nAction: "+action+"\nAction Input: "+json.dumps(args)
                calls.append(kwargs)
                usage=SimpleNamespace(prompt_tokens=10,completion_tokens=5,
                    model_dump=lambda **_:{"prompt_tokens":10,"completion_tokens":5})
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text),
                    finish_reason="stop")],usage=usage,model="fixture",id="fixture")
            return completion,calls
        reference,reference_calls=scripted()
        config={"model":{"model":"fixture","provider":"openai_compatible","api_base":"http://127.0.0.1:1",
                         "api_key":"offline-fixture","temperature":0.6,"max_tokens":diagnostic_tokens,
                         "timeout":60,"enable_thinking":False},
                "diagnosis":{"system":system,"fault_category":category,"case_name":name,
                             "dataset_root":str(ROOT),"save_root":str(base/"reference"),"max_iterations":4}}
        runner=module.build_model_runner(config["model"])
        client=runner.client
        runner.client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=reference)))
        try:
            registry=module.SymptomDagRegistry.load(module.PROJECT_ROOT/"harness"/"skills"/system,
                                                   expected_system=system)
            module.run_case(config,ROOT/"benchmark"/case,runner,registry)
        finally:
            client.close()
        test,test_calls=scripted()
        output=base/"adapter"
        result=execute(ROOT,case,output,model="fixture",temperature=0.6,steps=4,
                       diagnostic_tokens=diagnostic_tokens,qwen=True,endpoint="http://127.0.0.1:1",
                       secret="offline-fixture",fixture=test)
        first=json.loads((base/"reference"/system/"fixture"/category/name/(name+".json")).read_text())
        second=json.loads((output/"trace.json").read_text())
        def stable(trace):
            for row in trace["steps"]:
                row.pop("model_latency",None)
                row.pop("tool_latency",None)
            return trace
        assert reference_calls==test_calls and len(test_calls)==2
        assert all(kw.get("max_tokens")==diagnostic_tokens for kw in test_calls)
        assert stable(first)==stable(second)
        assert (output/"trace.json").read_bytes()==(output/"native"/system/"fixture"/category/name/(name+".json")).read_bytes()
        account=model_accounting(output/"model.jsonl")
        assert result["status"]=="accept" and result["model_calls"]==2 and result["tools"]==1
        assert not result["cdea"] and not result["asrs"] and account["total_tokens"]==30
        print(json.dumps({"native_baseline_parity":True,"identical_requests":2,"identical_native_trace_excluding_latency":True,
                          "native_entry":result["native_entry"],"cdea":False,"asrs":False,"live_model_requests":0}))


if __name__=="__main__":
    main()
