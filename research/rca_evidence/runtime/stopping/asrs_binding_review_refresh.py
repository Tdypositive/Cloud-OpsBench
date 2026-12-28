"""Identity-only receipt refresh for the selective ASRS review boundary."""
from asrs_review_boundary import refs_current

def binding_review_refresh(ledger,candidate,info,after,followups):
    """Allow the current draft into review, not directly into acceptance."""
    lead=after.get("proposed")
    if (candidate.identity!=lead or candidate.scope!="snapshot"
            or info.get("validator")!="snapshot_code_defect_context"
            or not isinstance(lead,str) or "@app/" not in lead or len(followups)!=1):
        return None
    read,=followups
    entry=read.get("receipt") or {}
    args=entry.get("args") or {}
    ref=entry.get("step")
    source=lead.split("@app/",1)[1]
    if (read.get("status")!="read" or entry.get("status")!="observed" or entry.get("error")
            or entry.get("tool")!="DescribeResource" or args.get("resource_type") not in {"deployment","deployments"}
            or not source or args.get("namespace")!=ledger.namespace or args.get("name")!=source
            or type(ref) is not int or ref>=0 or len(ledger.entries)==0 or ledger.entries[-1]!=entry
            or not refs_current(ledger,{ref}) or ref not in candidate.binding.positive):
        return None
    before=read.get("decision_before") or {}
    if before.get("proposed")!=lead or before.get("acceptance_policy")!=after.get("acceptance_policy"):
        return None
    if any((before.get(k) or [])!=(after.get(k) or []) for k in (
           "material_rivals","conflicting_candidates","eligible","local_bml_candidates","unresolved_rivals")):
        return None
    if before.get("bounded_certificate") or after.get("bounded_certificate"):
        return None
    a,b=before.get("conditions"),after.get("conditions")
    if not isinstance(a,dict) or not isinstance(b,dict) or set(a)!=set(b) or lead not in a:
        return None
    if not isinstance(a[lead],dict) or not isinstance(b[lead],dict) or a[lead].get("B")!="unknown" or b[lead].get("B")!="supported":
        return None
    for identity,prior in a.items():
        current=b[identity]
        if not isinstance(prior,dict) or not isinstance(current,dict) or set(prior)!=set("BMLX") or set(current)!=set("BMLX"):
            return None
        if any(prior[k]!=current[k] for k in "MLX"):
            return None
        if prior["B"]!=current["B"] and not (
                identity.endswith("@app/"+source) and prior["B"]=="unknown" and current["B"]=="supported"):
            return None
    return dict(ref=ref,scope="exact_same_app_binding_refresh_only",
                requires_semantic_review=True,native_acceptance_authorized=False)
