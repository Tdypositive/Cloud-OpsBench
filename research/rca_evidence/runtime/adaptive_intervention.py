"""One-turn intervention control based on actual native diagnostic progress.

No learned success probabilities, permanent penalties, stopping authority,
or changes to native actions. An absent tracked effect is not a useless read.
"""
from copy import deepcopy

POLICY="native_progress_yield_v1"


def decide(ledger, history):
    if not hasattr(ledger,"actions"):
        return dict(policy=POLICY,mode="ordinary",reason="legacy_policy")
    if not history:
        return dict(policy=POLICY,mode="ordinary",reason="initial")
    step=history[-1]
    base=dict(policy=POLICY,step=step.step_id,mode="ordinary")
    if step.action_type!="tool" or step.error:
        return dict(base,reason="no_fresh_native_tool_return")
    # Do not attribute an earlier automatic observation or stale native
    # result to the latest decision. Every qualifying receipt must match.
    if not ledger.actions or ledger.actions[-1]["ref"]!=step.step_id or step.step_id<=0:
        return dict(base,reason="no_current_native_receipt")
    effect=ledger.actions[-1]["effect"]
    if effect["outcome"] not in ("receipt_bound_key_verdict","receipt_bound_local_contrast"):
        return dict(base,reason="no_direct_key_progress")
    if effect["conflicts"] or effect["lost"] or effect["lost_local_contrasts"]:
        return dict(base,reason="mixed_or_conflicting_progress")
    current=ledger.state["Q"]
    witnesses=[]
    for change in effect["attributed"]:
        h,k=change["candidate"],change["condition"]
        if k not in "ML":  # X alone does not protect a local investigation.
            continue
        conditions=current.get(h,{}).get("conditions",{})
        if conditions.get("B",{}).get("verdict")!="supported":
            continue
        if any(f["verdict"]=="conflict" for f in conditions.values()):
            continue
        finding=conditions[k]
        polarity="positive" if change["after"]=="supported" else "negative"
        if finding["verdict"]==change["after"] and step.step_id in finding[polarity]:
            witnesses.append(dict(candidate=h,condition=k,verdict=change["after"],ref=step.step_id))
    if not witnesses:
        return dict(base,reason="key_progress_not_currently_bound")
    return dict(base,mode="yield",reason="current_native_local_key_progress",
                witnesses=witnesses)


def run_ordinary_acquisition(acquisition,history,remaining_models,decision):
    """Gate the entire optional pre-request chain, not just advance()."""
    if decision["mode"]=="yield":
        return None
    acquired=acquisition.advance(remaining_models)
    if acquired is None and history:
        acquired=acquisition.advance_reused_comparison(history[-1],remaining_models)
    acquisition.complete_comparison_batch(acquired,remaining_models)
    resource_read=acquisition.complete_resource_comparison(acquired,remaining_models)
    effect_read=acquisition.complete_effect_context(remaining_models)
    return acquired if acquired is not None else resource_read or effect_read


def record_semantic_use(frame, ledger, records):
    """Record model-cited actual reads, not proof of correctness or adoption.

    A citation from an admitted proposal proves that the model referenced a
    visible exact span; it does not prove entailment, influence or benefit.
    """
    by_ref={a["ref"]:a for a in ledger.actions}
    automatic={r["read"]["receipt"]["step"] for r in records
               if (r.get("read") or {}).get("receipt")}
    refs=sorted({c["ref"] for p in frame["proposals"] for c in p["citations"]})
    return dict(step=frame["step"],cited_native_refs=[r for r in refs if r>0 and r in by_ref],
                cited_cdea_refs=[r for r in refs if r in automatic and r in by_ref],
                other_refs=[r for r in refs if r not in automatic and r<=0],
                scope="citation_use_not_entailment_or_causal_benefit")
