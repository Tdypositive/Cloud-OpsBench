"""Fixed-prefix audit of first-reuse investigation guidance on round 14.

Use exact historical receipts visible in the actual diagnostic prompt.
The updated planner is read-only; compare displayed options to historical
actions only after planning. Probe only distinct actually admitted options
on isolated recorded-snapshot forks, never on the original prefix. No model
calls, ground-truth access, counterfactual outcome or raw evidence export.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import traceback

from cdea_fixed_prefix_replay import read, verified_receipts, NoExecution, MARKER


def probe(ledger,option,registry,native):
    from copy import deepcopy
    from contextlib import redirect_stdout,redirect_stderr
    from io import StringIO
    from native_treatment import ChargedNativeTools
    from asrs_runtime_plan import execute_planned_read
    from shared_gap_loop import append_observation
    from cdea_comparison_inputs import comparison_inputs
    from native_cdea_acquisition import cdea_evidence_version
    original=deepcopy(ledger.entries)
    fork=deepcopy(ledger)
    version=cdea_evidence_version(fork,registry)
    tools=ChargedNativeTools(native.ToolExecutor(registry),1)
    wire={k:option[k] for k in ("tool","arguments")}
    with redirect_stdout(StringIO()),redirect_stderr(StringIO()):
        result=execute_planned_read(fork,tools,wire,append=append_observation)
    assert ledger.entries==original and tools.calls<=1
    receipt=result.get("receipt")
    if receipt is None:
        return {"tool":wire["tool"],"charged_calls":tools.calls,"appended":False,
                "historical_ledger_unchanged":True}
    assert result["action"]==wire and len(fork.entries)==len(original)+1
    assert fork.entries[:-1]==original and receipt["step"]<0 and tools.calls==1
    observed=receipt["status"]=="observed" and not receipt.get("error")
    comparison=comparison_inputs(fork)
    return {"tool":wire["tool"],"charged_calls":tools.calls,"appended":True,
            "historical_ledger_unchanged":True,"observed":observed,
            "new_observed_identity":cdea_evidence_version(fork,registry)!=version,
            "new_cross_channel_input":bool(comparison and any(
                i["ref"]==receipt["step"] for a in comparison["applications"] for i in a["inputs"])),
            "same_raw_as_prior_observation":observed and any(
                e["status"]=="observed" and e["observation_sha256"]==receipt["observation_sha256"] for e in original)}


def main(root,runs,out):
    sys.path.insert(0,str(root/"research/rca_evidence/runtime"))
    from adapters import engine
    from native_baseline import native_module
    from evidence_ledger import EvidenceLedger
    from native_cdea_acquisition import NativeCDEA
    from cdea_actions import validated_arguments
    from observation_helpers import action_key
    plan=read(runs/"plan.json")
    totals=Counter()
    result=[]
    with engine(root) as runtime:
        native=native_module(root)
        rules=runtime.component.load_rules()
        for assignment in plan["assignments"]:
            case=assignment["case"]
            system,category,_=case.split("/")
            meta=read(root/"benchmark"/case/"metadata.json")
            ns=str(meta.get("namespace") or native.DEFAULT_NAMESPACE[system])
            registry=native.build_tool_registry(native.create_k8s_tools(str(root/"benchmark"/case),
                system=native.TOOL_SYSTEM[system],fault_category=category))
            for arm in assignment["arms"]:
                if arm not in {"native_cdea","native_cdea_asrs"}:
                    continue
                path=runs/case/arm
                entries,rows=verified_receipts(path)
                by_ref={r["step"]:r for r in rows}
                trace=read(path/"trace.json")["steps"]
                events=read(path/"reviews.json")
                numbered={a["model_call"] for e in events for a in e.get("review_attempts",[])
                          if type(a.get("model_call")) is int}
                journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
                diag=[r for r in journal if r["round"] not in numbered and r.get("request_kind")!="performance_semantic_shadow"]
                assert len(diag)==len(trace)
                ledger=EvidenceLedger(ns)
                history=[]
                counts=Counter()
                witnesses=[]
                probes={}
                settings=read(path/"result.json")["settings"]
                for step,model in zip(trace,diag,strict=True):
                    prompt=model["prompt"]
                    assert prompt==step["prompt"] and sha256(prompt.encode()).hexdigest()==model["prompt_sha256"]
                    auto=json.loads(prompt.rsplit(MARKER,1)[1]) if MARKER in prompt else []
                    refs={r["ref"] for r in auto}
                    assert len(refs)==len(auto)
                    for item in auto:
                        r=by_ref[item["ref"]]
                        assert (item["tool"],item["arguments"],item["observation"])==(r["tool"],r["arguments"],r["observation"])
                    refs|={e["step"] for e in entries if 0<e["step"]<step["step_id"]}
                    prefix=entries[:len(refs)]
                    assert {e["step"] for e in prefix}==refs and ledger.entries==prefix[:len(ledger.entries)]
                    for e in prefix[len(ledger.entries):]:
                        r=by_ref[e["step"]]
                        ledger.append(SimpleNamespace(step_id=r["step"],action_type="tool",action_name=r["tool"],
                            action_input=r["arguments"],observation=r["observation"],error=r["error"]))
                        assert ledger.entries[-1]==e
                    counts["verified_diagnostic_prefixes"]+=1
                    previous=history[-1] if history else None
                    if previous and previous.action_type=="internal" and previous.action_name=="ReuseObservation":
                        counts["post_reuse_prefixes"]+=1
                        remaining=max(0,settings["tools"]-len(prefix))
                        planner=NativeCDEA(ledger,NoExecution(remaining),registry,runtime.component,rules)
                        rendered=planner.reuse_investigation_context(previous)
                        old_visible="## CDEA current investigation options\n" in prompt
                        options=[]
                        conditional=False
                        if rendered:
                            counts["verified_reuse_guidance"]+=1
                            counts["new_earlier_guidance"]+=not old_visible
                            data=json.loads(rendered.rsplit("\n",1)[1])
                            options=list(data["admitted_options"])
                            if data["conditional_comparison_option"]:
                                options.append(data["conditional_comparison_option"])
                                conditional=True
                            observed={e["step"] for e in ledger.entries if e["status"]=="observed" and not e.get("error")}
                            attempted={action_key(e["tool"],a) for e in ledger.entries
                                if (a:=validated_arguments(e["tool"],e["args"],registry,ns)) is not None}
                            for option in options:
                                a=validated_arguments(option["tool"],option["arguments"],registry,ns)
                                assert a is not None and option["basis_refs"] and set(option["basis_refs"])<=observed
                                key=action_key(option["tool"],a)
                                assert key not in attempted
                                if key not in probes:
                                    probes[key]=probe(ledger,option,registry,native)
                                    probes[key]["first_prefix_step"]=step["step_id"]
                                    counts["isolated_snapshot_reads"]+=probes[key]["charged_calls"]
                                    counts["isolated_observed_returns"]+=bool(probes[key].get("observed"))
                                    counts["isolated_new_cross_channel_inputs"]+=bool(probes[key].get("new_cross_channel_input"))
                        counts["frontier_nonempty"]+=bool(options)
                        counts["conditional_option"]+=conditional
                        counts["new_earlier_nonempty_guidance"]+=bool(options) and not old_visible
                        counts["historical_next_action_reuse"]+=step.get("action_name")=="ReuseObservation"
                        next_name=step.get("action_name")
                        next_args=step.get("action_input")
                        if next_name=="ReuseObservation":
                            next_name=(next_args or {}).get("requested_tool")
                            next_args=(next_args or {}).get("requested_arguments")
                        match=any(o["tool"]==next_name and o["arguments"]==next_args for o in options)
                        counts["historical_next_action_matches_option"]+=match
                        witnesses.append({"after_step":previous.step_id,"next_step":step["step_id"],
                            "old_frontier_visible":old_visible,"new_guidance_verified":bool(rendered),
                            "options":len(options),"conditional_option":conditional,
                            "next_historical_reuse":step.get("action_name")=="ReuseObservation",
                            "next_historical_action_matches_option":match,
                            "guidance_chars":len(rendered)})
                    history.append(SimpleNamespace(step_id=step["step_id"],action_type=step.get("action_type"),
                        action_name=step.get("action_name"),action_input=step.get("action_input"),error=step.get("error")))
                totals.update(counts)
                result.append({"case":case,"arm":arm,"counts":dict(counts),"witnesses":witnesses,"distinct_option_probes":list(probes.values())})
                print(json.dumps({"reuse_frontier_replay":result[-1]},sort_keys=True),flush=True)
    assert len(result)==6 and totals["verified_diagnostic_prefixes"]==43
    report={"scope":"fixed_prefix_guidance_not_counterfactual_diagnosis","new_model_requests":0,"isolated_snapshot_tool_calls":totals["isolated_snapshot_reads"],
            "budget":"nominal_remaining_receipt_count_not_charged_executor","totals":dict(totals),"rows":result}
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,sort_keys=True))
    print(json.dumps({"reuse_frontier_summary":dict(totals)},sort_keys=True),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","runs","out"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    try:
        main(a.root.resolve(),a.runs.resolve(),a.out.resolve())
    except Exception as exc:
        traceback.print_tb(exc.__traceback__)
        sys.exit("Reuse frontier replay failed: "+type(exc).__name__)
