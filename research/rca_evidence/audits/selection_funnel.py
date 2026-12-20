"""Matched one-factor removals on observed tool prefixes. Never read labels."""
from collections import Counter,defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import json

import advisor_plan
import candidate_action_value as value
import cdea_quality
from adapters import REPO,engine
from cdea_actions import validated_arguments
from observation_helpers import action_key
from cdea import advice_decision,ranking_mode
from cdea_mechanism_context import mechanism_pool
from cdea_online_state import OnlineLedger
from native_cdea_acquisition import NativeCDEA
from knowledge_path_audit import histories,restore


def signatures(plan):
    return {c.signature for c in plan[1]} if plan else set()


def measured_plan(agent,stats):
    """Only count unique wires reaching advisor_plan.select_check per prefix."""
    ledger=agent.ledger
    registry=agent.registry
    def key(tool,args):
        canonical=validated_arguments(tool,args,registry,ledger.namespace)
        if canonical is None:
            return None
        return action_key(tool,canonical)
    prior={key(e["tool"],e["args"]) for e in ledger.entries}
    gate=advisor_plan.select_check
    offered=set()
    admitted=set()
    invalid=set()
    def inspect(rows,*args,**kwargs):
        for row in rows:
            item=key(row["tool"],row["arguments"])
            if item is None:
                invalid.add(json.dumps([row["tool"],row["arguments"]],sort_keys=True))
            else:
                offered.add(item)
        chosen,allowed=gate(rows,*args,**kwargs)
        admitted.update(key(row["tool"],row["arguments"]) for row in allowed)
        return chosen,allowed
    with patch.object(advisor_plan,"select_check",inspect):
        plan,_=agent._plan()
    assert admitted<=offered and not admitted & prior
    counts=stats["validator"]
    counts["wire_occurrences"]+=len(offered)+len(invalid)
    counts["invalid"]+=len(invalid)
    counts["prior"]+=len(prior & offered)
    counts["other_rejection"]+=len(offered-prior-admitted)
    counts["admitted"]+=len(admitted)
    stats["validator_pool"][len(admitted)]+=1
    return plan


def neutral(fn):
    def wrapped(*args,**kwargs):
        result=fn(*args,**kwargs)
        if result and result["status"]=="evaluated":
            return dict(result,ranks={k:(0,)*len(v) for k,v in result["ranks"].items()})
        return result
    return wrapped


def audit(agent,stats,*,tie=None):
    ledger=agent.ledger
    state=ledger.state
    plan=measured_plan(agent,stats)
    raw=signatures(plan)
    stats["planned"][len(raw)]+=1
    stats["hypotheses"][len(state["V"])]+=1
    effect=state["A"][-1]["effect"]
    stats["effects"][effect["outcome"]]+=1
    fresh=effect["outcome"] in ("receipt_bound_object_verdict","receipt_bound_key_verdict")
    if fresh:
        stats["fresh_plans"][len(raw)]+=1
    if not raw:
        stats["pool"][0]+=1
        stats["feasible"][0]+=1
        return
    question,checks,_=plan
    pool,kind=mechanism_pool(checks,None)
    stats["filter"][kind]+=1
    stats["pool"][len(pool)]+=1
    def select(options=pool,contrast=ledger,candidates=state):
        return advice_decision(question,options,None,contrast_ledger=contrast,candidate_state=candidates)
    with patch.object(value,"receipt_continuation",wraps=value.receipt_continuation) as feedback:
        result=select()
    stats["feasible"][result["policy_comparison"]["feasible_actions"]]+=1
    selected=result["selected"]
    counts=stats["selection"]
    counts["selected"]+=selected is not None
    counts["limited"]+=result["policy_comparison"]["search_limited"]
    counts["multiple_feasible"]+=result["policy_comparison"]["feasible_actions"]>1
    counts["trimmed"]+=len(pool)<len(raw)
    counts["direct_fill_diff"]+=result["policy_comparison"]["status"]=="different"
    counts["question_plan"]+=question.startswith("CDEA diagnostic question:")
    for name in ("quality_priority","joint_priority","contrast_priority","candidate_value_priority","local_link_test_priority"):
        counts[name]+=name in result
    pref=result.get("candidate_value_priority",{})
    counts["typed_opportunity"]+=any(pref.get("nway_test_opportunities",{}).values())
    counts["feedback_considered"]+=feedback.called
    counts["feedback_winner"]+="receipt_continuation" in pref
    if feedback.called:
        _,_,eligible,old,quality=feedback.call_args.args
        same=[c for c in pool if c.signature in eligible and quality[c.signature]==quality[old]]
        axes=sorted({axis for c in same for _,axis in value.obligations(c,pool,None)})
        stats["tie_axes"]["".join(axes) or "none"]+=1
        stats["tie_tools"]["+".join(sorted(c.tool for c in same))]+=1
        stats["tie_single_latest_ref"][sum(tuple(c.evidence_refs)==(state["E"][-1],) for c in same)]+=1
        if tie is not None:
            tie(same,selected)
        stats["feedback_tie_size"][len(same)]+=1
        stats["feedback_effects"][effect["outcome"]]+=1
        counts["feedback_fresh"]+=fresh
        counts["feedback_fresh_tie"]+=fresh and len(same)>1
    # All alternatives act on the same state. Removing a ranking dimension
    # keeps typed eligibility and search limits unchanged.
    diffs=stats["changed"]
    diffs["mechanism_pool"]+=select(checks)["selected"]!=selected
    diffs["contrast"]+=select(contrast=None)["selected"]!=selected
    diffs["candidate_layer"]+=select(candidates=None)["selected"]!=selected
    with patch.object(value,"receipt_continuation",return_value=None):
        diffs["feedback"]+=select()["selected"]!=selected
    with patch.object(value,"nway_tests",return_value=[]):
        diffs["typed_discriminator"]+=select()["selected"]!=selected
    for name in ("rank_evidence_actions","joint_profiles"):
        with patch.object(cdea_quality,name,neutral(getattr(cdea_quality,name))):
            diffs[name]+=select()["selected"]!=selected
    with ranking_mode("legacy"):
        diffs["legacy"]+=select()["selected"]!=selected
    with patch("cdea_diagnostic_goals.diagnostic_question_plan",return_value=None):
        alternative,_=agent._plan()
    if alternative:
        alt,_=mechanism_pool(alternative[1],None)
        other=advice_decision(alternative[0],alt,None,contrast_ledger=ledger,candidate_state=state)["selected"]
    else:
        other=None
    diffs["question_to_none"]+=bool(selected and not other)
    diffs["question_to_other"]+=bool(selected and other and selected!=other)
    assert result==select()


def main():
    with TemporaryDirectory() as folder,engine(REPO) as rt:
        from tools.cloudops import create_k8s_tools,build_tool_registry
        root=Path(folder)
        (root/"tool_cache.json").write_text("{}")
        registry=build_tool_registry(create_k8s_tools(str(root),system="boutique"))
        restore(root/"data",include=lambda p:p.name in {"trace.json","model.jsonl"})
        stats=defaultdict(Counter)
        rules=rt.component.load_rules()
        for ns,steps in histories(root/"data",stats["archive"]):
            ledger=OnlineLedger(ns,rt.component,rules)
            agent=NativeCDEA(ledger,None,registry,rt.component,rules)
            for step in steps:
                if step["action_type"]=="tool":
                    ledger.append(SimpleNamespace(**step))
                    audit(agent,stats)
        for k,v in sorted(stats.items()):
            print("FUNNEL",k,json.dumps(v,sort_keys=True))
        for k in ("validator_pool","planned","pool","feasible","hypotheses","effects"):
            assert sum(stats[k].values())==576
        assert stats["archive"]["traces"]==112 and stats["selection"]["selected"]==296


if __name__=="__main__":
    main()
