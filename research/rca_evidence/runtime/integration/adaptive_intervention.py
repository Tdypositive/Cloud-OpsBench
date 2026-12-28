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
        if decision.get("reason")=="new_bound_object_finding" and decision.get("tier")=="observation":
            follow=getattr(acquisition,"continue_bound_local_test",None)
            if follow:
                return follow(history,remaining_models,decision)
        # Preserve the yield for general investigation. A newly verified
        # named port mismatch can complete its own one-receipt context before
        # the model's next decision, without exploring another scope.
        if decision.get("tier")=="verified":
            follow=getattr(acquisition,"continue_named_endpoint_on_yield",None)
            if follow:
                return follow(history,remaining_models,decision)
        return None
    expire=getattr(acquisition,"expire_placement_prerequisite",None)
    if expire:
        expire(history)
    acquired=acquisition.advance(remaining_models)
    if acquired is None and history:
        acquired=acquisition.advance_reused_comparison(history[-1],remaining_models)
    named_template=getattr(acquisition,"complete_named_service_template",None)
    if named_template:
        named_template(acquired,remaining_models)
    acquisition.complete_comparison_batch(acquired,remaining_models)
    resource_read=acquisition.complete_resource_comparison(acquired,remaining_models)
    effect_read=acquisition.complete_effect_context(remaining_models)
    ordinary=acquired if acquired is not None else resource_read or effect_read
    if ordinary is not None:
        return ordinary
    continuation=getattr(acquisition,"continue_placement_prerequisite",None)
    return continuation(history,remaining_models) if continuation else None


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


def _edge_key(p):
    return p["candidate"],p["condition"],p["direction"]


def semantic_progress(ledger, frame, previous_frames):
    """A new, active, noncontradictory claim is a weak scheduling signal.

    Paraphrases and additional citations of an already proposed edge do not
    renew this signal. No semantic entailment or finding is created here.
    """
    if not frame or not frame.get("parsed"):
        return []
    prior={_edge_key(p) for f in previous_frames for p in f["proposals"]}
    candidates=ledger.state.get("semantic",{}).get("H_proposed",{})
    new={}
    for p in frame["proposals"]:
        key=_edge_key(p)
        h=candidates.get(p["candidate"],{})
        if (key in prior or p["condition"] not in "ML" or h.get("canonical_status")!="mapped"):
            continue
        v=ledger.state["V"].get(h["canonical_identity"],{})
        if v.get("B")!="supported" or any(v.get(k) in ("refuted","conflict") for k in "BML"):
            continue
        edges=h["edges"]
        if any(e["condition"]==p["condition"] and e["direction"]!=p["direction"] for e in edges):
            continue
        active=next((e for e in edges if all(e[k]==p[k] for k in
            ("condition","direction","interpretation","citations","source_hashes"))),None)
        if active is None or active.get("independent_candidate_check") in ("disagrees","conflict"):
            continue
        new[key]=dict(candidate=h["canonical_identity"],condition=p["condition"],
                      direction=p["direction"],refs=sorted({c["ref"] for c in p["citations"]}),
                      semantic_entailment="unverified")
    return list(new.values())


def layered_decide(ledger,history,*,frame=None,previous_frames=(),previous_intervention=None):
    """Separate verification, semantic interpretation and observation progress.

    Soft courtesy is one decision, with ordinary planning on the next.
    Strong receipt-bound local progress retains the original strict gate.
    Never use unknown, repeated, unavailable or solely source-coverage changes.
    """
    strict=decide(ledger,history)
    if strict["mode"]=="yield":
        return dict(strict,tier="verified")
    base=dict(strict,tier="none")
    if not history or not hasattr(ledger,"actions"):
        return base
    step=history[-1]
    if (step.action_type!="tool" or step.error or step.step_id<=0
            or not ledger.actions or ledger.actions[-1]["ref"]!=step.step_id):
        return base
    action=ledger.actions[-1]
    effect=action["effect"]
    outcome=effect["outcome"]
    if outcome in ("repeat","unavailable","receipt_bound_conflict") or (
            effect["conflicts"] or effect["lost"] or effect["lost_local_contrasts"]
            or ledger.state.get("conflicts") or ledger.state.get("conflicting_pods")
            or any(f["verdict"]=="conflict" for q in ledger.state["Q"].values()
                   for f in q["conditions"].values())):
        return dict(base,reason="soft_yield_blocked_by_conflict_or_unavailable")
    if (previous_intervention or {}).get("mode")=="yield":
        return dict(base,reason="ordinary_reassessment_after_yield")
    # Model-claimed semantics are advisory only. In the real trace, old
    # aggregate receipts supported different mechanisms and caused courtesy
    # yields without new discriminating evidence. Preserve claim audit but
    # never skip acquisition solely because a new tentative edge exists.
    if outcome=="receipt_bound_object_verdict":
        witnesses=[]
        for c in effect["attributed"]:
            if c["condition"]!="B":
                continue
            finding=ledger.state["Q"].get(c["candidate"],{}).get("conditions",{}).get("B",{})
            polarity="positive" if c["after"]=="supported" else "negative"
            if finding.get("verdict")==c["after"] and step.step_id in finding.get(polarity,[]):
                witnesses.append(dict(candidate=c["candidate"],condition="B",ref=step.step_id,
                                      verdict=c["after"]))
        if witnesses:
            return dict(base,mode="yield",tier="observation",reason="new_bound_object_finding",witnesses=witnesses)
    goals=action.get("delta",{}).get("changed_goals",[])
    if outcome=="comparison_input_change" and goals:
        return dict(base,mode="yield",tier="observation",reason="tracked_comparison_input_changed",
                    witnesses=[dict(ref=step.step_id,goals=sorted(set(goals)))])
    return base
