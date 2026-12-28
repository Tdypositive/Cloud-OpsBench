"""Replay ordinary pre-request acquisition including its automatic observations.

Archived agent actions remain fixed. No model, scoring labels or new drafts.
"""
from collections import Counter,defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from adapters import REPO,engine
from adaptive_intervention import layered_decide,run_ordinary_acquisition
from cdea import advice_decision,ranking_mode
from cdea_online_state import OnlineLedger
from knowledge_path_audit import histories,restore
from native_cdea_acquisition import NativeCDEA
from native_treatment import ChargedNativeTools
from score_frozen_gates import locate


def replay(ns,steps,registry,rt,rules,stats,variant):
    def dispatch(tool,args):
        with redirect_stdout(StringIO()):
            raw=registry[tool]._run(**args)
        return dict(observation=raw if isinstance(raw,str) else json.dumps(raw),error=None)
    calls=stats[variant]
    def choose(*args,**kwargs):
        calls["planner_calls"]+=1
        if variant=="legacy":
            with ranking_mode("legacy"):
                decision=advice_decision(*args,**kwargs)
        else:
            decision=advice_decision(*args,**kwargs)
        if variant=="full":
            from selection_funnel import neutral
            import cdea_quality
            from candidate_action_value import receipt_continuation
            changed=stats["decision_ablation"]
            for name in ("rank_evidence_actions","joint_profiles"):
                with patch.object(cdea_quality,name,neutral(getattr(cdea_quality,name))):
                    changed[name]+=advice_decision(*args,**kwargs)["selected"]!=decision["selected"]
            for name,disabled in (("candidate_state",None),("contrast_ledger",None)):
                changed[name]+=advice_decision(*args,**dict(kwargs,**{name:disabled}))["selected"]!=decision["selected"]
            with patch("candidate_action_value.receipt_continuation",wraps=receipt_continuation) as feedback:
                assert advice_decision(*args,**kwargs)==decision
                if feedback.called:
                    _,state,eligible,old,quality=feedback.call_args.args
                    stats["actual_tie_effect"][state["A"][-1]["effect"]["outcome"]]+=1
                    stats["actual_tie_size"][sum(quality[s]==quality[old] for s in eligible)]+=1
            with ranking_mode("legacy"):
                changed["legacy"]+=advice_decision(*args,**kwargs)["selected"]!=decision["selected"]
        calls["multi"]+=decision["policy_comparison"]["feasible_actions"]>1
        calls["typed"]+=bool(decision.get("candidate_value_priority"))
        calls["vs_fill"]+=decision["policy_comparison"]["status"]=="different"
        return decision
    ledger=OnlineLedger(ns,rt.component,rules)
    tools=ChargedNativeTools(SimpleNamespace(execute=dispatch),200)
    agent=NativeCDEA(ledger,tools,registry,rt.component,rules)
    history=[]
    previous=None
    reads=[]
    with patch("native_cdea_acquisition.advice_decision",choose):
        for step in steps:
            if step["action_type"]!="tool":
                continue
            calls["prefixes"]+=1
            history.append(SimpleNamespace(**step))
            ledger.append(history[-1])
            ledger.update_semantics([])
            previous=layered_decide(ledger,history,previous_intervention=previous)
            calls["yield"]+=previous["mode"]=="yield"
            start=len(ledger.entries)
            run_ordinary_acquisition(agent,history,200,previous)
            entries=ledger.entries[start:]
            calls["active_prefixes"]+=bool(entries)
            for e in entries:
                assert e["step"]<0
                reads.append((step["step_id"],e["tool"],e["args"],e["observation_sha256"]))
                stats[variant+"_tools"][e["tool"]]+=1
    assert tools.calls==len(reads) and not tools.budget_blocked
    calls["reads"]+=len(reads)
    calls["active_traces"]+=bool(reads)
    for a in ledger.actions:
        if a["ref"]<0:
            stats[variant+"_effects"][a["effect"]["outcome"]]+=1
    return reads,ledger.state["V"]


def main():
    with TemporaryDirectory() as folder,engine(REPO) as rt:
        from tools.cloudops import build_tool_registry,create_k8s_tools
        root=Path(folder)
        restore(root,include=lambda p:p.name in {"trace.json","model.jsonl","plan.json"})
        rules=rt.component.load_rules()
        stats=defaultdict(Counter)
        cases=set()
        for path,ns,steps in histories(root,stats["archive"],include_path=True):
            case=locate(path)
            if case is None:
                stats["pairs"]["unlinked"]+=1
                continue
            cases.add(case)
            stats["pairs"]["traces"]+=1
            def trial(arm):
                registry=build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                                                    system="boutique",fault_category=case[0]))
                return replay(ns,steps,registry,rt,rules,stats,arm)
            full=trial("full")
            legacy=trial("legacy")
            with patch("cdea_contrast.choose",return_value=None):
                no_contrast=trial("no_contrast")
            with patch("candidate_action_value.receipt_continuation",return_value=None):
                no_feedback=trial("no_feedback")
            for k,alternate in (("legacy",legacy),("no_feedback",no_feedback),("no_contrast",no_contrast)):
                stats["pairs"][k+"_sequence_changed"]+=full[0]!=alternate[0]
                stats["pairs"][k+"_verdicts_changed"]+=full[1]!=alternate[1]
            for axis in "BMLX":
                a,b=full[1],legacy[1]
                for h in a.keys()|b.keys():
                    left=a.get(h,{}).get(axis,"absent")
                    right=b.get(h,{}).get(axis,"absent")
                    if left!=right:
                        stats["legacy_to_full"][axis+"_"+right+"_to_"+left]+=1
        stats["pairs"]["cases"]=len(cases)
        for k,v in sorted(stats.items()):
            print("AUTO",k,json.dumps(v,sort_keys=True))
        assert stats["archive"]["traces"]==112
        assert stats["full"]["prefixes"]==stats["legacy"]["prefixes"]==stats["no_feedback"]["prefixes"]


if __name__=="__main__":
    main()
