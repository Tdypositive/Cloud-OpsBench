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
