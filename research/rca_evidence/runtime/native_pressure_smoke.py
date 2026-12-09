"""Adversarial controlled-model stress through the actual native harness.

The fixture deliberately ignores recovery guidance; it measures the limits
of a controller, not live-model behavior or causal correctness. Source
identities are obtained from native observations, never evaluation labels.
Run each scenario in a fresh process (archived runtime imports are scoped).
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from native_baseline import ROOT,native_module
from native_treatment import execute
from diagnostic_isolation_probe import metadata_canary,guarded_completion,verify_isolation
from native_receipt_reuse import verify_reuse
from native_progress import MARKER
from performance_code_scope import listed_paths


def main(scenario):
    combined=scenario=="stubborn"
    case="boutique/codedefect/91" if combined else "boutique/performance/1"
    native=native_module(ROOT)
    with metadata_canary(ROOT/"benchmark"/case) as isolation:
        registry=native.build_tool_registry(native.create_k8s_tools(str(ROOT/"benchmark"/case),
            system="boutique",fault_category=case.split("/")[1]))
        executor=native.ToolExecutor(registry)
        if combined:
            from evidence_ledger import EvidenceLedger
            from asrs_code_defect import oom_source_inquiries
            from observation_helpers import rows
            listing={"resource_type":"pods","namespace":"boutique","name":""}
            raw=executor.execute("GetResources",listing)["observation"]
            eligible=[]
            for pod in rows(raw,["NAME","READY","STATUS"]):
                args={"resource_type":"pods","namespace":"boutique","name":pod}
                result=executor.execute("DescribeResource",args)
                ledger=EvidenceLedger("boutique")
                ledger.append(SimpleNamespace(step_id=1,action_name="DescribeResource",action_input=args,
                    observation=result.get("observation"),error=result.get("error")))
                offers=oom_source_inquiries(ledger)
                if offers:
                    eligible.append((args,offers[0][0]["arguments"]["app_name"]))
            assert len(eligible)==1
            pod,app=eligible[0]
            prefix=[("GetResources",listing),("DescribeResource",pod)]
        else:
            from asrs_performance import alert_rows
            raw=executor.execute("GetAlerts",{})["observation"]
            targets=[r["target"] for r in alert_rows(raw) if r.get("cpu_signal",{}).get("latency_increases")]
            assert len(targets)==1
            app=targets[0].removeprefix("app/")
            prefix=[("GetAlerts",{}),("GetAppYAML",{"app_name":app}),("ListCodeFiles",{"app_name":app})]
        paths=listed_paths(executor.execute("ListCodeFiles",{"app_name":app})["observation"],app)
        assert len(paths)>=2
        reads=[("GetSourceCode",{"app_name":app,"file_path":p}) for p in paths]
        skills=native.SymptomDagRegistry.load(native.PROJECT_ROOT/"harness"/"skills"/"boutique",expected_system="boutique")
        ids=sorted(x["symptom_id"] for x in skills.catalog())
        assert len(ids)>=2
    assert not isolation["label_read_attempts"] and not isolation["canary_leaks"]
    prefix+=reads[:2]
    cycles=[]
    for i in range(32):
        if scenario in {"mixed","stubborn"} and i%8==4:
            cycles.append(("SelectSymptom",{"symptom_id":ids[(i//8)%2]}))
        elif scenario in {"mixed","stubborn"} and i%8==6:
            cycles.append(("__invalid__",{}))
        else:
            cycles.append(reads[0 if scenario=="repeat" else i%2])
    # Stubborn combined arm never submits: shared common budget must be
    # exhausted without synthetic acceptance or a provider call beyond it.
    draft={"key_evidence_summary":"Controlled pressure-test submission, not causal evaluation.",
           "top_3_predictions":[{"rank":i,"root_cause":cause,"fault_object":"app/"+app}
                for i,cause in enumerate(("pod_cpu_overload","pod_network_delay","code_busy_loop"),1)]}
    tail=[reads[2] if len(reads)>2 else ("GetServiceDependencies",{"service_name":app}),
          ("Submit",draft)] if not combined else []
    actions=prefix+cycles+tail
    limit=len(actions)
    prompts=[]
    def completion(**kw):
        assert not kw.get("response_format"),"No ASRS review before real Submit"
        assert len(prompts)<limit
        tool,args=actions[len(prompts)]
        prompt=kw["messages"][0]["content"]
        prompts.append(prompt)
        # A bounded, deliberately redundant diagnostic explanation (not
        # a fake token measurement). Keep every original reply archived.
        thought=("Repeated inspection of an already recorded observation. "*20
                 if len(prompts)>len(prefix) and tool=="GetSourceCode" else "Controlled pressure fixture.")
        content=("unparseable controlled output" if tool=="__invalid__" else
                 "Thought: "+thought+"\nAction: "+tool+"\nAction Input: "+json.dumps(args))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=10,completion_tokens=5,model_dump=lambda **_:
                {"prompt_tokens":10,"completion_tokens":5}),model="fixture",id="fixture")
    with TemporaryDirectory() as tmp:
        out=Path(tmp)/"arm"
        with metadata_canary(ROOT/"benchmark"/case) as guard:
            sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=guarded_completion(completion,guard))))
            result=execute(ROOT,case,out,cdea=True,asrs=combined,settings={"tools":20,"models":limit,
                "diagnostic_tokens":2048,"review_tokens":2048},model="fixture",temperature=.6,qwen=True,sdk=sdk)
        verify_isolation(guard)
        trace=json.loads((out/"trace.json").read_text())
        ledger=json.loads((out/"ledger.json").read_text())
        advice=json.loads((out/"advice.json").read_text())
        reviews=json.loads((out/"reviews.json").read_text())
        assert result["model_calls"]==len(prompts)==limit
        assert result["tools"]<=20 and not reviews
        assert verify_reuse(trace,ledger,result["reused_native_attempts"],cdea=True)>=20
        assert sum(s["action_type"]=="invalid" for s in trace["steps"])==(0 if scenario=="repeat" else 4)
        assert sum(MARKER in p for p in prompts)>=20
        # No internal synthetic Submit or evidence entry.
        assert len([s for s in trace["steps"] if s["action_type"]=="submit"])==int(not combined)
        assert result["status"]==("max_steps" if combined else "accept")
        assert result["predictions"]==([] if combined else draft["top_3_predictions"])
        reads_charged=[r for r in advice if r["status"]=="read"]
        keys=[json.dumps([r["read"]["action"]["tool"],r["read"]["action"]["arguments"]],sort_keys=True)
              for r in reads_charged]
        assert len(keys)==len(set(keys)),"Repeated automatic read"
        # All actual observed references stay present in the final
        # diagnostic prompt. Native evidence exact text; automatic JSON.
        last=prompts[-1]
        frontier_marker="## CDEA current investigation options"
        assert sum(frontier_marker in p for p in prompts)>=20
        # A final Submit request may legitimately follow a novel receipt.
        # Prove this using exact observed identities in the two real request
        # prefixes, not the scripted intention or a change in step count.
        from native_cdea_acquisition import observed_identity
        automatic_marker="## Recorded CDEA automatic observations\n"
        def visible_version(i):
            prompt=prompts[i]
            auto=json.loads(prompt.rsplit(automatic_marker,1)[1]) if automatic_marker in prompt else []
            refs={r["ref"] for r in auto}
            before=trace["steps"][i]["step_id"]
            visible=[e for e in ledger if 0<e["step"]<before or e["step"] in refs]
            return {identity for e in visible if (identity:=observed_identity(e,registry,"boutique")) is not None}
        fresh_at_final=bool(visible_version(len(prompts)-1)-visible_version(len(prompts)-2))
        if frontier_marker not in last:
            assert not combined and fresh_at_final, "Guidance disappeared without novel observed evidence"
            assert MARKER not in last, "Stale warning survived evidence reset"
        elif fresh_at_final:
            # Acquisition recovery can add a receipt after composing a
            # warning; the current frontier itself must describe the new state.
            assert MARKER in last
        # Every displayed frontier is bounded, novel and registered, and
        # grounded in a receipt visible in that exact request. Validate
        # separately from the detector's warning count.
        from cdea_actions import validated_arguments
        from observation_helpers import action_key
        frontier_options=0
        for i,prompt in enumerate(prompts):
            if frontier_marker not in prompt:
                continue
            section=prompt.split(frontier_marker+"\n",1)[1]
            data=json.loads(section.split("\n",1)[1].split("\n\n",1)[0])
            opts=data["admitted_options"]
            assert len(opts)<=4
            auto=json.loads(prompt.rsplit(automatic_marker,1)[1]) if automatic_marker in prompt else []
            refs={r["ref"] for r in auto}
            before=trace["steps"][i]["step_id"]
            prior=[e for e in ledger if 0<e["step"]<before or e["step"] in refs]
            observed={e["step"] for e in prior if e["status"]=="observed" and not e.get("error")}
            attempted={action_key(e["tool"],args) for e in prior
                       if (args:=validated_arguments(e["tool"],e["args"],registry,"boutique")) is not None}
            for option in opts:
                args=validated_arguments(option["tool"],option["arguments"],registry,"boutique")
                assert args is not None and action_key(option["tool"],args) not in attempted
                assert option["basis_refs"] and set(option["basis_refs"])<=observed
                assert 1<=option["minimum_batch_reads"]<=data["remaining_tools"]
                frontier_options+=1
        groups=last.count("verified no-op reads referenced the same unchanged")
        assert 1<=groups<=len({s["action_input"]["source_step"] for s in trace["steps"]
                               if s.get("action_name")=="ReuseObservation"})
        marker="## Recorded CDEA automatic observations\n"
        auto=json.loads(last.rsplit(marker,1)[1]) if marker in last else []
        by_ref={r["ref"]:r["observation"] for r in auto}
        obs=json.loads((out/"observations.json").read_text())
        for row in obs:
            if row["status"]!="observed":
                continue
            if row["step"]<0:
                assert by_ref.get(row["step"])==row["observation"]
            elif row["step"]<trace["steps"][-1]["step_id"]:
                # An identical native observation may be represented by its
                # earlier complete raw receipt, not deleted.
                assert row["observation"] in last
        print(json.dumps({"native_pressure":{"scenario":scenario,"case":case,"combined":combined,
            "diagnostic_requests":len(prompts),"shared_model_limit":limit,"actual_tools":result["tools"],
            "automatic_reads":len(reads_charged),"reused_receipts":result["reused_native_attempts"],
            "warning_requests":sum(MARKER in p for p in prompts),"invalid_steps":sum(s["action_type"]=="invalid" for s in trace["steps"]),
            "aggregated_reuse_groups_in_last_prompt":groups,
            "material_frontier_requests":sum(frontier_marker in p for p in prompts),
            "frontier_options_validated":frontier_options,"fresh_evidence_at_final_request":fresh_at_final,
            "frontier_at_final_request":frontier_marker in last,
            "first_prompt_chars":len(prompts[0]),"post_prefix_prompt_chars":len(prompts[len(prefix)]),
            "last_prompt_chars":len(last),"total_prompt_chars":sum(map(len,prompts)),
            "status":result["status"],"all_observed_receipts_visible":True,"synthetic_submit":False,
            "paid_model_calls":0,"live_token_savings_established":False,
            "semantic_correctness_established":False}},sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("scenario",choices=["repeat","mixed","stubborn"])
    main(p.parse_args().scenario)
