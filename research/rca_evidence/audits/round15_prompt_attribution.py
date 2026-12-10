"""Round-15 actual context projection and displayed frontier audit.

This is NOT tokenizer attribution or a counterfactual LLM run. Reconstruct
the frozen native history projection and compare it to the actual prompt.
Never treat historical repetitions across stateless requests as safe
deletion opportunities. Only numeric aggregates and controlled IDs leave
the private runner; no models, tools, scoring changes or raw exports.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import traceback

from cdea_fixed_prefix_replay import read, verified_receipts, MARKER


def audit(root,runs,out):
    sys.path.insert(0,str(root/"research/rca_evidence/runtime"))
    sys.path.insert(0,str(root/"agents/cloudops_skill_agent"))
    from runtime.core import StepRecord,CaseState
    from harness.context import ContextBuilder
    from evidence_ledger import EvidenceLedger
    from native_context_projection import project_state
    from native_baseline import native_module
    native=native_module(root)
    plan=read(runs/"plan.json")
    result=[]
    for assignment in plan["assignments"]:
        case=assignment["case"]
        for arm in assignment["arms"]:
            path=runs/case/arm
            cdea=arm in {"native_cdea","native_cdea_asrs"}
            trace=read(path/"trace.json")
            events=read(path/"reviews.json") if arm!="native_baseline" else []
            numbered={a["model_call"] for e in events for a in e.get("review_attempts",[])
                      if type(a.get("model_call")) is int}
            journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
            diagnostic=[r for r in journal if r["round"] not in numbered
                        and r.get("request_kind")!="performance_semantic_shadow"]
            assert len(diagnostic)==len(trace["steps"])
            system=case.split("/")[0]
            meta=read(root/"benchmark"/case/"metadata.json")
            ns=str(meta.get("namespace") or native.DEFAULT_NAMESPACE[system])
            ledger=EvidenceLedger(ns)
            entries,observations=verified_receipts(path) if cdea else ([],[])
            by_ref={r["step"]:r for r in observations}
            state=CaseState(case_id=case,system_name=system,question=trace["question"])
            totals=Counter()
            detail=[]
            seen_observation=set()
            seen_auto=set()
            for raw_step,model in zip(trace["steps"],diagnostic,strict=True):
                step=StepRecord(**raw_step)
                prompt=model["prompt"]
                assert step.prompt==prompt and sha256(prompt.encode()).hexdigest()==model["prompt_sha256"]
                automatic=json.loads(prompt.rsplit(MARKER,1)[1]) if MARKER in prompt else []
                auto_refs={r["ref"] for r in automatic}
                assert len(auto_refs)==len(automatic)
                for item in automatic:
                    row=by_ref[item["ref"]]
                    assert (item["tool"],item["arguments"],item["observation"])==(row["tool"],row["arguments"],row["observation"])
                refs=auto_refs|{e["step"] for e in entries if 0<e["step"]<step.step_id}
                prefix=entries[:len(refs)]
                assert {e["step"] for e in prefix}==refs and ledger.entries==prefix[:len(ledger.entries)]
                # Base history is built before a possible automatic recovery.
                # Try only actual chronological prefixes with all previous
                # native receipts. An exact rendered-history match is required.
                matched=None
                # The original runtime formats the heading and all steps
                # through its own builder. The state visible at base.build
                # may precede auto reads made by the later recovery hook.
                pending=prefix[len(ledger.entries):]
                required_native={e["step"] for e in prefix if e["step"]>0}
                for i in range(len(pending)+1):
                    if i:
                        e=pending[i-1]
                        r=by_ref[e["step"]]
                        ledger.append(SimpleNamespace(step_id=r["step"],action_name=r["tool"],
                            action_input=r["arguments"],observation=r["observation"],error=r["error"],action_type="tool"))
                        assert ledger.entries[-1]==e
                    if not required_native<={e["step"] for e in ledger.entries}:
                        continue
                    candidate,projection_refs=project_state(state,ledger,aggregate_reuses=True,compact_identical_thoughts=True) if cdea else (state,[])
                    rendered=ContextBuilder._build_history_section(ContextBuilder,candidate)
                    marker=rendered+"\n\n## Current Case\n"
                    location=prompt.find(marker)
                    if location>=0 and prompt.count(marker)==1:
                        expanded,_=project_state(state,ledger,aggregate_reuses=True) if cdea else (state,[])
                        matched=(candidate,rendered,location,expanded,projection_refs)
                if matched is None:
                    print(json.dumps({"unmatched_history":{"case":case,"arm":arm,"step":step.step_id,
                         "native_steps":len(state.history),"visible_receipts":len(prefix)}}),flush=True)
                    raise AssertionError("Exact frozen history rendering not located")
                view,history,pos,expanded,projection_refs=matched
                before=prompt[:pos]
                rest=prompt[pos+len(history):]
                auto=rest.rsplit(MARKER,1)[1] if MARKER in rest else ""
                row=Counter({"prompt_chars":len(prompt),"pre_history_chars":len(before),
                             "native_history_chars":len(history),"automatic_json_chars":len(auto),
                             "remaining_context_chars":len(rest)-len(auto),"verified_prompts":1})
                assert sum(row[k] for k in ("pre_history_chars","native_history_chars","automatic_json_chars","remaining_context_chars"))==len(prompt)
                row["native_thought_chars"]=sum(len(s.thought or "") for s in view.history)
                original={x.step_id:x for x in expanded.history}
                assert list(original)==[x.step_id for x in view.history]
                thought_refs={r["step"]:r for r in projection_refs if r.get("kind")=="identical_thought_reference"}
                for item in view.history:
                    previous=original[item.step_id]
                    assert all(getattr(item,k)==getattr(previous,k) for k in
                        ("observation","action_type","action_name","action_input","error"))
                    if item.step_id in thought_refs:
                        r=thought_refs[item.step_id]
                        source=original[r["source_step"]]
                        assert source.step_id<item.step_id and source.thought==previous.thought
                        assert sha256(previous.thought.encode()).hexdigest()==r["sha256"]
                        assert next(x for x in view.history if x.step_id==source.step_id).thought==source.thought
                    else:
                        assert item.thought==previous.thought
                row["actual_thought_references"]=len(thought_refs)
                row["actual_thought_net_chars"]=sum(r["removed_chars"] for r in thought_refs.values())
                assert len(ContextBuilder._build_history_section(ContextBuilder,expanded))-len(history)==row["actual_thought_net_chars"]
                # Measure actual displayed frontier and subsequent action,
                # not a hypothetical recommendation on a different state.
                previous=state.history[-1] if state.history else None
                after_reuse=bool(previous and previous.action_type=="internal" and previous.action_name=="ReuseObservation")
                row["post_reuse_prefix"]=int(after_reuse)
                header="\n\n## CDEA current investigation options\n"
                if cdea and header in rest:
                    content=rest.split(header,1)[1]
                    data=json.loads(content.split("\n",2)[1])
                    assert data["scope"]=="current_material_cdea_plan_not_exhaustive_native_action_space"
                    ordinary=data["admitted_options"]
                    conditional=data.get("conditional_comparison_option")
                    options=ordinary+([conditional] if conditional else [])
                    observed={e["step"] for e in ledger.entries if e["status"]=="observed" and not e.get("error")}
                    for option in options:
                        assert option["basis_refs"] and set(option["basis_refs"])<=observed
                        assert not any(e["tool"]==option["tool"] and e["args"]==option["arguments"] for e in ledger.entries)
                    adopted=step.action_type=="tool" and any(
                        o["tool"]==step.action_name and o["arguments"]==step.action_input for o in options)
                    row["frontier_visible"]=1
                    row["frontier_after_reuse"]=int(after_reuse)
                    row["frontier_nonempty"]=int(bool(options))
                    row["conditional_visible"]=int(bool(conditional))
                    row["frontier_adopted"]=int(adopted)
                    row["frontier_adopted_observed"]=int(adopted and any(
                        e["step"]==step.step_id and e["status"]=="observed" and not e.get("error") for e in entries))
                row["native_observation_chars"]=sum(len(s.observation or "") for s in view.history if s.action_type=="tool")
                row["native_internal_observation_chars"]=sum(len(s.observation or "") for s in view.history if s.action_type!="tool")
                row["native_history_other_chars"]=len(history)-row["native_thought_chars"]-row["native_observation_chars"]-row["native_internal_observation_chars"]
                for s in view.history:
                    if s.action_type=="tool" and isinstance(s.observation,str):
                        key=(s.step_id,sha256(s.observation.encode()).hexdigest())
                        row["native_repeat_observation_chars"]+=len(s.observation) if key in seen_observation else 0
                        seen_observation.add(key)
                for item in automatic:
                    raw=item["observation"]
                    row["automatic_raw_chars"]+=len(raw)
                    row["automatic_repeat_raw_chars"]+=len(raw) if item["ref"] in seen_auto else 0
                    seen_auto.add(item["ref"])
                usage=model.get("usage") or {}
                assert type(usage.get("prompt_tokens")) is int
                row["input_tokens"]=usage["prompt_tokens"]
                totals.update(row)
                detail.append({"step":step.step_id,"action_type":step.action_type if step.action_type in {"tool","internal","invalid","submit"} else "other",
                               "reuse":step.action_name=="ReuseObservation",**dict(row)})
                state.history.append(step)
            report={"case":case,"arm":arm,"diagnostic_requests":len(detail),"totals":dict(totals),"rows":detail}
            result.append(report)
            print(json.dumps({"round15_prompt_attribution":report},sort_keys=True),flush=True)
    assert len(result)==12
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps({"scope":"exact_character_attribution_not_token_counterfactual",
        "new_model_requests":0,"new_tool_calls":0,"runs":result},indent=2,sort_keys=True))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","runs","out"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    try:
        audit(a.root.resolve(),a.runs.resolve(),a.out.resolve())
    except Exception as e:
        traceback.print_tb(e.__traceback__)
        sys.exit("Prompt attribution failed: "+type(e).__name__)
