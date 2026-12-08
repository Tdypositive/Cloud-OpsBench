"""ASRS-only model-directed continuation, without acquisition ranking.

Hold an insufficient draft when there is an independently admitted fresh
test of a missing local condition or of the displayed semantic scope.
Do not dispatch, rank or recommend tools. An unchanged observation set
cannot earn another hold, even if the model changes the draft wording.
"""
from cdea_actions import select_check
from observation_helpers import action_key


def evidence_version(ledger):
    return frozenset((action_key(e["tool"],e["args"]),e["observation_sha256"])
                     for e in ledger.entries if e["status"]=="observed" and not e.get("error"))


def continuation(evaluated,proposed,ledger,registry,gate,*,remaining_tools,
                 remaining_models,previous_version):
    if (remaining_tools<1 or remaining_models<3 or gate.get("decision")!="abstain"
            or gate.get("terminal_status") not in {"stalled","provisionally_resolved"}):
        return None
    version=evidence_version(ledger)
    if version==previous_version:
        return None
    lead=next(((c,i) for c,i in evaluated if c.identity==proposed),None)
    if lead is None:
        return None
    candidate,info=lead
    conditions=candidate.conditions
    if any(v in {"conflict","refuted"} for v in conditions.values()):
        return None
    if gate.get("conflicting_candidates"):
        return None
    unknown=[k for k in "BML" if conditions[k]=="unknown"]
    offers=[]
    if unknown:
        for key in ("next_checks","graded_binding_next_checks","semantic_source_checks"):
            offers.extend(info.get(key) or [])
    blockers=set(gate.get("material_rivals") or [])
    blockers.update((gate.get("observable_competition") or {}).get("pending_discriminative_reads") or [])
    for rival,detail in evaluated:
        if rival.identity in blockers:
            offers.extend(detail.get("next_checks") or detail.get("graded_binding_next_checks") or [])
    # Admission is used only as a reachability test. Discard the selected
    # action and do not expose tool identities or arguments to the model.
    admitted=[]
    for offer in offers:
        _,allowed=select_check([offer],ledger,registry)
        admitted.extend(allowed)
    if not admitted:
        return None
    return version,{"reason":"Evidence is not yet sufficient to stop. A fresh scoped investigation is available. Use the original tools and observations to resolve the remaining uncertainty, then submit a fresh diagnosis. Do not repeat unchanged reads or treat missing data as refutation.",
                    "unresolved_local_conditions":unknown,
                    "material_competition_pending":bool(blockers),
                    "displayed_source_scope_incomplete":bool(info.get("semantic_source_checks")),
                    "condition_meanings":{"B":"object binding","M":"local failure mechanism","L":"observed effect linkage"},
                    "scope":"model_directed_investigation_not_tool_selection"}
