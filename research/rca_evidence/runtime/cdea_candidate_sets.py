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
    return {e["step"] for e in ledger.entries
            if type(e.get("step")) is int and e["step"]!=0 and e.get("status")=="observed"
            and not e.get("error") and e.get("tool")!="CheckServiceConnectivity"}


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
        groups.append(dict(group,members=members,omitted_members=len(group["members"])-len(members)))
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
    if not rows:
        return None
    # Use the limited prompt space for a witnessed comparison first. This
    # is not a score or an ordering of candidates.
    rows.sort(key=lambda row: (not row["peers"], row["axis"] == "X"))
    ordered = temporal_order(evaluated, observed)
    return dict(changes=rows[:4], omitted=len(rows[4:]),
                event_order=ordered[:2] or "unknown", initiating_change="unknown",
                upstream_downstream="unknown", mutual_exclusion="unknown",
                task="Reconsider your current lead against these changes using the cited evidence. "
                     "B binds the object, M is local, L links the effect, X concerns alternatives. "
                     "If another M now has support, compare L and any verified change, not counts or read order. "
                     "Joint snapshot coverage cannot identify the trigger. Retain uncertainty when tied; "
                     "no extra check or rank change is required. Keep the original output format.")
