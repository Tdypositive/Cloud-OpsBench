"""Evaluate nominal action opportunities on fixed historical prefixes.

No action execution, no provider, no scoring labels, no counterfactual
trajectory or accuracy claim. Compare old and new ranking on the same pool.
"""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
from adapters import engine
from native_baseline import native_module
from cdea_online_state import OnlineLedger
from native_cdea_acquisition import NativeCDEA
from cdea_mechanism_context import mechanism_pool
from candidate_action_value import apply,live_pairs,pair_targets
from cdea import advice_decision
from semantic_candidate_check import public_catalog
from semantic_sidecar_parser import SemanticSidecarParser


def read(path):
    return json.loads(path.read_text())


def case_replay(root,case,arm):
    plan=read(root/"plan.json")
    path=root/case/arm
    result=read(path/"result.json")
    trace=read(path/"trace.json")
    observations=read(path/"observations.json")
    expected=read(path/"ledger.json")
    old=result["online_evidence"]
    frames=old["semantic_shadow"]["frames"]
    interventions=old["interventions"]
    assert len(observations)==len(expected)==result["tools"]
    assert len(frames)==len(interventions)==len(trace["steps"])
    counts=Counter()
    system,category,_=case.split("/")
    with engine(ROOT) as runtime:
        native=native_module(ROOT)
        from runtime.contracts import root_cause_list_str, VALID_NODES, SYSTEM_VALID_SERVICES, SYSTEM_VALID_NAMESPACES
        system_key=native.TOOL_SYSTEM[system]
        catalog=public_catalog(root_cause_list_str,VALID_NODES,SYSTEM_VALID_SERVICES[system_key],SYSTEM_VALID_NAMESPACES[system_key])
        registry=native.build_tool_registry(native.create_k8s_tools(str(ROOT/"benchmark"/case),
                    system=system_key,fault_category=category))
        ledger=OnlineLedger(trace["metadata"]["namespace"],runtime.component,
                            runtime.component.load_rules(),candidate_catalog=catalog)
        budget=plan["settings"]["tools"]
        tools=SimpleNamespace(remaining=budget,calls=0)
        acquisition=NativeCDEA(ledger,tools,registry,runtime.component,runtime.component.load_rules())
        adapter=SemanticSidecarParser(native.OutputParser())
        pos=0
        last_prompt_prefix=0

        def advance(target):
            nonlocal pos
            assert pos<=target<=len(observations)
            while pos<target:
                o,e=observations[pos],expected[pos]
                assert sha256(o["observation"].encode()).hexdigest()==e["observation_sha256"]
                ledger.append(SimpleNamespace(step_id=o["step"],action_name=o["tool"],
                    action_input=o["arguments"],observation=o["observation"],error=o["error"]))
                assert ledger.entries[-1]==e
                pos+=1
                counts["verified_receipts"]+=1
            tools.calls=pos
            tools.remaining=budget-pos

        for index,(frame,intervention,step) in enumerate(zip(frames,interventions,trace["steps"],strict=True)):
            assert frame["step"]==intervention["request_step"]==step["step_id"]
            advance(intervention["tool_calls_before"])
            if index:
                # Use exactly the proposals that were admitted in the original
                # experiment, not newly generated claims or recovered actions.
                previous=frames[index-1]
                assert all(c["ref"] in previous["visible_refs"] for p in previous["proposals"] for c in p["citations"])
                ledger.update_semantics(previous["proposals"])
            state=ledger.state
            pairs=state.get("semantic",{}).get("claim_comparisons",[])
            bound=live_pairs(state)
            counts["request_prefixes"]+=1
            counts["shared_claim_pair_prefixes"]+=bool(pairs)
            counts["bound_pair_prefixes"]+=bool(bound)
            planned,_=acquisition._plan() if tools.remaining else (None,0)
            status="no_current_plan"
            if planned:
                question,checks,_=planned
                checks,_=mechanism_pool(checks,tools.remaining)
                counts["plan_prefixes"]+=1
                targeted=any(pair_targets(c,checks,tools.remaining,state) for c in checks)
                counts["nominal_pair_test_prefixes"]+=targeted
                before=apply(checks,advice_decision(question,checks,tools.remaining,
                    "cdea",contrast_ledger=ledger),tools.remaining,state["V"])
                after=advice_decision(question,checks,tools.remaining,"cdea",
                    contrast_ledger=ledger,candidate_state=state)
                pref=after.get("candidate_value_priority",{})
                status=pref.get("status","no_eligible_typed_rank")
                counts["ranking_evaluated_prefixes"]+=bool(pref)
                counts["selection_changed_prefixes"]+=before.get("selected")!=after.get("selected")
                counts["selected_pair_test_prefixes"]+=bool(pref.get("selected_pair_tests"))
                if after.get("selected"):
                    assert after["selected"] in {c.signature for c in checks}
                    assert after["policy_comparison"]["cdea"]==after["selected"]
            if pairs:
                print(json.dumps(dict(case=case,request=step["step_id"],pairs=len(pairs),
                                      bound_pairs=len(bound),planning_status=status)))
            advance(intervention["tool_calls_after"])
            from cdea_diagnostic_goals import diagnostic_questions
            from cdea_scope_comparison import reconsideration
            events=reconsideration(ledger,ledger.actions[last_prompt_prefix:],
                diagnostic_questions(ledger,registry,tools.remaining))
            last_prompt_prefix=len(ledger.actions)
            counts["scope_reconsideration_prefixes"]+=bool(events)
            if events:
                print(json.dumps(dict(case=case,request=step["step_id"],reconsideration=events)))
            if step.get("action_type")=="invalid":
                raw=step.get("raw_model_output") or ""
                original=native.OutputParser().parse(raw)
                recovered=adapter.parse(raw)
                counts["historical_invalid"]+=1
                if original["type"]=="invalid" and recovered.get("semantic_tail"):
                    counts["adapter_recovers_native_prefix"]+=1
                    assert recovered["type"]=="tool"
                    assert recovered["action_input"]==native.OutputParser().parse(
                        raw.strip().rsplit("\n",1)[0])["action_input"]
        advance(len(observations))
        print(json.dumps(dict(case=case,counts=counts,executed_actions=0,provider_requests=0)))
    return counts


def main(root):
    plan=read(root/"plan.json")
    totals=Counter()
    # Native loader and archived validators own process-global imports.
    for a in plan["assignments"]:
        for arm in a["arms"]:
            p=subprocess.run([sys.executable,__file__,str(root),a["case"],arm],
                             capture_output=True,text=True)
            if p.returncode:
                sys.stderr.write(p.stderr)
                raise SystemExit(p.returncode)
            print(p.stdout,end="")
            totals.update(json.loads(p.stdout.strip().splitlines()[-1])["counts"])
    assert totals["verified_receipts"]>0 and totals["request_prefixes"]>0
    print(json.dumps(dict(fixed_prefix_audit_complete=True,totals=totals,provider_requests=0,
                          executed_actions=0,labels_accessed=False,changed_accuracy_estimated=False)))


if __name__=="__main__":
    if len(sys.argv)>2:
        case_replay(Path(sys.argv[1]),sys.argv[2],sys.argv[3])
    else:
        main(Path(sys.argv[1]))
