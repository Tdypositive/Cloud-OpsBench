"""Offline CDEA proposal. Only a scoped ledger and the ordinary tool schema enter this module."""
from cdea_gap_guidance import frontier
from cdea_workload_checks import EMPTY as EMPTY, agreement, annotate, discovery


def plan(ledger,registry,mode):
    if mode not in ("current","discovery","broad","focused","direct"):
        raise ValueError(mode)
    offered,reason=frontier(ledger,registry)
    if reason=="offer":
        return "+".join(offered[0]["goals"]),offered[0]["check"]
    if mode=="current" or reason!="no_admissible_check":
        return reason,None
    shared=None if mode=='discovery' else agreement(ledger,registry,mode)
    if shared:
        return "shared_binding",shared
    if any(c.conditions["B"]=="supported" and c.conditions["M"]=="supported" for c,_ in ledger.evaluated):
        return "local_evidence",None
    return discovery(ledger,registry) or ("handoff",None)

def feedback(ledger):
    """Project source-bound local alternatives without selecting a winner or issuing Submit."""
    valid={e["step"] for e in ledger.entries if e["status"]=="observed" and not e.get("error")}
    alternatives=[]
    if ledger.state.get("conflicts") or ledger.state.get("conflicting_pods"):
        return dict(cautions=annotate(ledger),alternatives=[],limit="Resolve conflicting sources first.")
    for c,info in ledger.evaluated:
        if (info.get("candidate_source")!="observed" or
                not all(c.conditions.get(k)=="supported" for k in "BM") or
                any(v in ("conflict","refuted") for v in c.conditions.values())):
            continue
        refs={}
        for k in "BMLX":
            fact=info.get("conditions",{}).get(k,{})
            if c.conditions.get(k)!="supported":
                continue
            basis=set(fact.get("positive",[]))
            if (fact.get("verdict")!="supported" or not basis or not basis<=valid or fact.get("negative") or fact.get("source_conflicts")):
                break
            refs[k]=sorted(basis)
        else:
            cause,_,obj=c.identity.partition("@")
            alternatives.append(dict(fault_object=obj,root_cause=cause,refs=refs))
    return dict(cautions=annotate(ledger),alternatives=alternatives,
                limit="Unranked local evidence only. Check the incident link and competing explanations separately.")
