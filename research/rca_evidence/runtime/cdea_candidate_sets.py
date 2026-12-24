"""Deterministic, open-world candidate cohorts over already observed evidence."""
from collections import defaultdict

POLICY="typed_open_candidate_sets_v1"
AXES=("B","M","L","X")


def connectivity_readback(entry, raw):
    """The frozen snapshot API exposes no independent cache-hit provenance."""
    if entry.get("tool")!="CheckServiceConnectivity":
        return None
    if entry.get("error"):
        return "tool_error_not_measurement"
    if isinstance(raw,str) and raw.strip()=="Connection failed":
        return "uncaptured_or_failed_indistinguishable"
    return "capture_provenance_not_exposed"


def usable_refs(ledger):
    """Gate only this new cohort authority, never native receipt storage.

    Frozen connectivity summaries remain in native context as possible
    coarse reachability observations. No response-only cache-hit marker or
    path metric is available, so no connectivity receipt is a local cohort
    anchor here. Other independent validators' contracts are unchanged.
    """
    from cdea_query_identity import contract_of,resource_query_qualified
    contract=contract_of(ledger)
    return {e["step"] for e in ledger.entries
            if type(e.get("step")) is int and e["step"]!=0 and e.get("status")=="observed"
            and not e.get("error") and e.get("tool")!="CheckServiceConnectivity"
            # Historical compact receipt views do not always include tool or
            # arguments. Do not dereference or requalify those views unless
            # this incident explicitly binds the new registered contract.
            and (contract is None or (isinstance(e.get("tool"),str) and isinstance(e.get("args"),dict)
                 and resource_query_qualified(ledger,e["tool"],e["args"])))}


def _refs(values, supported):
    return sorted(set(v for v in values if type(v) is int and v in supported))


def _finding(finding, refs):
    p=_refs(finding.get("positive",()),refs)
    n=_refs(finding.get("negative",()),refs)
    c=_refs(finding.get("source_conflicts",()),refs)
    verdict=finding.get("verdict","unknown")
    if (verdict not in ("supported","refuted","conflict")
            or (verdict=="supported" and not p)
            or (verdict=="refuted" and not n)
            or (verdict=="conflict" and not (c or p and n))):
        verdict="unknown"
    return dict(verdict=verdict,positive=p,negative=n,source_conflicts=c)


def _cohort(scope, kind, members):
    return dict(scope=scope,kind=kind,members=members,coverage="unknown",
                relation="may_cooccur_not_assumed_exclusive",ranking="none")


def build_sets(ledger, independent_questions, diagnostic_questions):
    """Only snapshot validator questions and typed observation relationships.

    No semantic proposals; no ground truth or unresolved cache. Aggregate
    context can suggest possible locations/mechanisms, not an action score.
    A separately observed local contradiction limits that local condition,
    not the rest of the incident's potentially omitted explanations.
    """
    observed=usable_refs(ledger)
    local=defaultdict(list)
    for candidate,row in sorted(independent_questions.items()):
        scope=row.get("scope")
        if (not isinstance(scope,(list,tuple)) or not scope
                or any(not isinstance(part,str) or not part for part in scope)):
            continue
        cond={k:_finding(row.get("conditions",{}).get(k,{}),observed) for k in AXES}
        if cond["B"]["verdict"]!="supported":
            continue
        status=("local_conflict" if any(cond[k]["verdict"]=="conflict" for k in "ML")
                else "locally_refuted" if any(cond[k]["verdict"]=="refuted" for k in "ML")
                else "locally_qualified" if all(cond[k]["verdict"]=="supported" for k in "ML")
                else "open")
        local[tuple(scope)].append(dict(candidate=candidate,status=status,conditions=cond))
    cohorts=[_cohort(list(k),"bound_local",v) for k,v in sorted(local.items()) if len(v)>=2]
    for q in diagnostic_questions:
        if q.get("goal")!="explain_network_scope_and_mechanism" or not isinstance(q.get("window"),str):
            continue
        bounds=_refs(q.get("basis_refs",()),observed)
        if not bounds:
            continue
        n=q.get("node_comparison",{})
        placement=_refs(q.get("placement",{}).get("basis_refs",()),observed)
        members={}
        for node,reasons in sorted(n.get("origins",{}).items()):
            context=_refs((bounds if "tcp_retransmission" in reasons else [])
                          +(placement if any(x.startswith("placement_of:") for x in reasons) else []),observed)
            if not context:
                continue
            for mechanism in n.get("mechanisms_to_compare",()):
                h=mechanism+"@"+node
                members[h]=dict(candidate=h,status="aggregate_context_only",basis_refs=context)
        for app in sorted(set(q.get("latency_scopes",()))):
            h="pod_network_delay@"+app
            members[h]=dict(candidate=h,status="aggregate_context_only",basis_refs=bounds)
        if len(members)>=2:
            cohorts.append(_cohort(["network_aggregate_window",q["window"]],"aggregate_context",
                                   [members[h] for h in sorted(members)]))
    return dict(policy=POLICY,sets=cohorts,coverage="unknown",exclusion="not_inferred")


def bounded_view(candidate_sets, *, max_sets=2, max_members=8):
    """Show a bounded subset without turning omission into rejection."""
    groups=[]
    all_sets=candidate_sets.get("sets",[])
    for group in all_sets[:max_sets]:
        members=[]
        for x in group["members"][:max_members]:
            if "conditions" in x:
                cond=x["conditions"]
                members.append(dict(candidate=x["candidate"],status=x["status"],
                    local={k:cond[k]["verdict"] for k in AXES},
                    distinguishing_refs={k:sorted(set(cond[k]["positive"]+cond[k]["negative"]))[:3]
                                         for k in "ML" if cond[k]["positive"] or cond[k]["negative"]}))
            else:
                members.append(x)
        visible={k:v for k,v in group.items() if k!="placement_controls"}
        groups.append(dict(visible,members=members,omitted_members=len(group["members"])-len(members)))
    return dict(policy=POLICY,sets=groups,omitted_sets=len(all_sets)-len(groups),
                coverage="unknown",task="Compare these scoped explanations; they may coexist. Unknown, omitted or unavailable is not exclusion.")


def temporal_order(evaluated, observed):
    """Ordered rejections from a single validated source, not a change log.

    Reuse the existing witness requirement (including non-overlapping age
    intervals); no ordering across tools, captures or tool call sequence.
    """
    from asrs_relations import historical_creation_pattern
    events = [(c, info) for c, info in evaluated if info.get("recorded_rejections")
              and not any(v == "conflict" for v in c.conditions.values())]
    rows = []
    for current, info in events:
        for older, details in events:
            pattern = historical_creation_pattern(current, info, older, details)
            if pattern and set(pattern["refs"]) <= observed:
                rows.append(dict(earlier=older.identity, later=current.identity,
                                 refs=pattern["refs"], scope="displayed_rejections_only"))
    return rows


def relative_linkage_advice(population, recent, observed):
    """One bounded re-comparison suggestion from independent local evidence.

    Only a new, exact receipt-supported positive/negative L contrast can
    qualify. A common observed receipt must witness both sides; independent
    validator scope must match. Every other member in the visible cohort
    must be locally refuted on L. Neither this nor omission is global X.
    """
    fresh = set()
    for action in recent:
        ref = action["ref"]
        effect = action["effect"]
        if ref not in observed or effect["outcome"] in {"repeat", "unavailable"}:
            continue
        for pair in effect.get("new_local_contrasts", []):
            if (pair.get("condition") == "L" and pair.get("current_ref_bound")
                    and ref in pair.get("positive_refs", []) and ref in pair.get("negative_refs", [])):
                fresh.add((pair["supported"], pair["refuted"], ref))
    offers = []
    if not fresh:
        return None
    for cohort in population["sets"]:
        if cohort["kind"] != "bound_local" or not cohort.get("scope"):
            continue
        members = {x["candidate"]: x["conditions"] for x in cohort["members"]}
        if len(members) < 2:
            continue
        if any(finding.get("source_conflicts") or finding["verdict"] == "conflict"
               for conditions in members.values() for finding in conditions.values()):
            continue
        qualified = [h for h, conditions in members.items()
                     if all(conditions[k]["verdict"] == "supported"
                            and _refs(conditions[k]["positive"], observed) for k in "BML")]
        if len(qualified) != 1:
            continue
        lead, = qualified
        alternatives = sorted(set(members) - {lead})
        if any(members[h]["B"]["verdict"] != "supported"
               or not _refs(members[h]["B"]["positive"], observed)
               or members[h]["L"]["verdict"] != "refuted" for h in alternatives):
            continue
        contrast = {}
        for rival in alternatives:
            common = sorted(set(members[lead]["L"]["positive"]) & set(members[rival]["L"]["negative"]) & observed)
            if not common:
                break
            contrast[rival] = common
        if len(contrast) != len(alternatives):
            continue
        changed = sorted({r for peer, refs in contrast.items() for r in refs if (lead, peer, r) in fresh})
        if not changed:
            continue
        offers.append(dict(status="local_same_receipt_linkage_contrast",
                           comparison_scope=list(cohort["scope"]),consider_ahead=lead,
                           contrast_against=alternatives,new_distinguishing_refs=changed,
                           shared_linkage_refs=contrast,
                           same_incident_identity="unverified",
                           limit="relative_to_these_validated_candidates_only_not_global_exclusion_or_submit"))
    # Multiple independently qualifying cohorts need more scope resolution,
    # not a tie-break based on incidental ordering, counts or cost.
    return offers[0] if len(offers) == 1 else None


def local_evidence_focus(population, recent, observed):
    """Report new evidence asymmetry within one scope, without suggesting a winner.

    Rejoin each change to the independent end-of-batch verdict. A new binding
    can make existing mechanism evidence comparable for the first time.
    """
    changes = set()
    for action in recent:
        ref, effect = action["ref"], action["effect"]
        if ref not in observed or effect["outcome"] in {"repeat", "unavailable"}:
            continue
        for row in effect.get("attributed", ()):
            if row.get("current_ref_bound", True) and row["before"] != row["after"]:
                changes.add((row["candidate"], row["condition"], row["after"], ref))
    if not changes:
        return None

    views = []
    for cohort in population["sets"]:
        if cohort["kind"] != "bound_local" or not cohort.get("scope"):
            continue
        members = {m["candidate"]: m["conditions"] for m in cohort["members"]}
        if len(members) < 2 or len(members) != len(cohort["members"]):
            continue
        groups, fresh = {}, set()
        for name, conditions in sorted(members.items()):
            if any(f["verdict"] == "conflict" or f.get("source_conflicts")
                   or (f["positive"] and f["negative"]) for f in conditions.values()):
                break
            facts = {}
            for axis in "BML":
                finding = conditions[axis]
                state = finding["verdict"]
                if state not in ("supported", "refuted"):
                    continue
                refs = _refs(finding["positive" if state == "supported" else "negative"], observed)
                if not refs:
                    continue
                changed = [r for r in refs if (name, axis, state, r) in changes]
                fresh.update(changed)
                facts[axis] = (state, (changed or refs)[0])
            if facts.get("B", (None,))[0] != "supported":
                break
            key = tuple(facts.get(k, ("unknown",))[0] for k in "ML")
            groups.setdefault(key, []).append([name, {k:v[1] for k,v in facts.items()}])
        else:
            if not fresh or not any("supported" in key for key in groups):
                continue
            if len(groups) == 1 and next(iter(groups))[0] != "supported":
                continue
            # Equal mechanisms need linkage evidence. Unknown is never a loss.
            rows = [dict(M=m, L=l, members=items[:2], omitted=len(items[2:]))
                    for (m,l),items in sorted(groups.items())]
            views.append(dict(scope=cohort["scope"], evidence=rows,
                              focus="compare_effect_links" if len({k[0] for k in groups}) == 1
                              else "compare_mechanisms_and_effects"))
    if not views:
        return None
    return dict(view=views[0], omitted_scopes=len(views)-1)


def comparison_update(population, recent, evaluated, observed):
    """Reconsider only receipt-bound changes that still hold at delivery.

    A tool batch may supersede its own result. Rejoin to the current,
    independent cohort and the exact finding after the whole batch. Never
    treat receipt order as incident order, or label every pair exclusive.
    """
    if not recent:
        return None
    by_candidate = {}
    for a in recent:
        effect = a["effect"]
        if a["ref"] not in observed or effect["outcome"] in {"repeat", "unavailable"}:
            continue
        for row in effect["attributed"] + effect["conflicts"]:
            if row.get("current_ref_bound", True):
                by_candidate[row["candidate"], row["condition"]] = (a["ref"], row)
    rows = []
    for group in population["sets"]:
        if group["kind"] != "bound_local":
            continue
        members = {m["candidate"]: m["conditions"] for m in group["members"]}
        for h, conditions in members.items():
            for axis in "MLX":
                if (h, axis) not in by_candidate:
                    continue
                ref, change = by_candidate[h, axis]
                finding = conditions[axis]
                sources = finding["positive"] + finding["negative"] + finding["source_conflicts"]
                if finding["verdict"] != change["after"] or ref not in sources:
                    continue
                # Unknown is not negative evidence. Keep unknown peers in
                # the typed cohort rather than repeating the whole list.
                peers = [dict(candidate=k, verdict=f[axis]["verdict"],
                              refs=(f[axis]["positive"] + f[axis]["negative"]
                                    + f[axis]["source_conflicts"])[:3])
                         for k, f in members.items() if k != h and f[axis]["verdict"] != "unknown"]
                pair_states = {p["verdict"] for p in peers}
                state = finding["verdict"]
                if state == "conflict":
                    relation = "conflicted_input"
                elif axis == "X":
                    relation = "exclusion_condition_only"
                elif {"supported", "refuted"} <= {state} | pair_states:
                    relation = "local_contrast_not_mutual_exclusion"
                elif state == "supported" and "supported" in pair_states:
                    relation = ("multiple_local_mechanisms_supported" if axis == "M"
                                else "competing_supported_links")
                else:
                    relation = "indeterminate"
                rows.append(dict(candidate=h, axis=axis, before=change["before"] or "unknown",
                                 after=state, ref=ref, relation=relation, peers=peers[:3],
                                 omitted_peers=max(0, len(peers)-3)))
    focus = local_evidence_focus(population, recent, observed)
    if not rows and not focus:
        return None
    # Use limited space for witnessed updates. Relative advice, when it
    # qualifies, is separate from the change log and never a score.
    rows.sort(key=lambda row: (not row["peers"], row["axis"] == "X"))
    ordered = temporal_order(evaluated, observed)
    result = dict(changes=rows[:4], omitted=len(rows[4:]),
                event_order=ordered[:2] or "unknown", initiating_change="unknown",
                upstream_downstream="unknown", mutual_exclusion="unknown",
                task="Reconsider your current lead against these changes using the cited evidence. "
                     "B binds the object, M is local, L links the effect, X concerns alternatives. "
                     "If another M now has support, compare L and any verified change, not counts or read order. "
                     "Joint snapshot coverage cannot identify the trigger. Retain uncertainty when tied; "
                     "no extra check or rank change is required. Keep the original output format.")
    relative = relative_linkage_advice(population, recent, observed)
    if relative is not None:
        result["relative_comparison_advice"] = relative
        result["relative_comparison_task"] = ("Reconsider the relative order of this pair or cohort from the cited "
            "current local linkage contrast. A shared receipt is not proof of a shared incident. "
            "Do not use this advice to eliminate hypotheses for the full incident or decide whether to submit.")
    elif focus:
        result["local_evidence_focus"] = focus
        result["task"] = ("Recheck the lead against these scoped [candidate, receipt refs] groups. "
                          "B binds objects, M supports local mechanisms, L links effects. "
                          "Compare verified effects and changes. Unknown or omitted is not refuted. "
                          "Mechanisms may coexist. No rank, exclusion or trigger follows from counts "
                          "or read order. Keep the original output format.")
    return result
