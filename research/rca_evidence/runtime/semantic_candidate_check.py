"""Map tentative hypotheses to public native candidate identities.

Independent snapshot validators judge the candidate's conditions, not whether
the model's interpretation follows from its cited quote. No stopping authority.
"""
import re
from asrs_snapshot import evaluate_snapshot


def public_catalog(root_causes, nodes, apps, namespaces):
    causes=dict(re.findall(r"(?m)^- ([a-z][a-z0-9_]+) \(Requires Target: (APP|NODE|NAMESPACE)\):",root_causes))
    return {"causes":{cause:kind.lower() for cause,kind in causes.items()},
            "objects":{"node":frozenset(nodes),"app":frozenset(apps),"namespace":frozenset(namespaces)}}


def canonical(object_name, mechanism, catalog):
    # Exact public ontology only: no substring, fuzzy, symptom or label matching.
    if not catalog or not isinstance(object_name,str) or not isinstance(mechanism,str):
        return None
    kind,sep,name=object_name.partition("/")
    if (not sep or not name or catalog["causes"].get(mechanism)!=kind
            or name not in catalog["objects"].get(kind,())):
        return None
    return dict(root_cause=mechanism,fault_object=object_name)


def evaluate_semantic(ledger, semantic, observed_rows, catalog, component, rules):
    by_id={c.identity:(c,i) for c,i in observed_rows}
    extra=[]
    visible={e["step"] for e in ledger.entries if e["status"]=="observed" and not e.get("error")}
    for h in semantic["H_proposed"].values():
        proposal=canonical(h["object"],h["mechanism"],catalog)
        if proposal is None:
            h["canonical_status"]="unmapped"
            continue
        identity=proposal["root_cause"]+"@"+proposal["fault_object"]
        if identity in by_id:
            candidate,info=by_id[identity]
        else:
            candidate,info=evaluate_snapshot(ledger,proposal,component,rules,observable=True)
            if candidate.identity!=identity:
                raise ValueError("Candidate identity mismatch")
            info=dict(info,candidate_source="semantic_proposal")
            by_id[identity]=(candidate,info)
            extra.append((candidate,info))
        conditions=info["conditions"]
        if any(not set(f[k])<=visible for f in conditions.values()
               for k in ("positive","negative","source_conflicts")):
            raise ValueError("Non-observed independent finding reference")
        h.update(canonical_status="mapped",canonical_identity=identity,
                 independent_validator=info["validator"],
                 independent_conditions=conditions)
        for edge in h["edges"]:
            f=conditions[edge["condition"]]
            verdict=f["verdict"]
            if verdict in ("unknown","conflict"):
                agreement=verdict
            else:
                agreement=("agrees" if (verdict=="supported")== (edge["direction"]=="supports")
                           else "disagrees")
            edge["independent_candidate_check"]=agreement
            # Agreement never proves the model's cited span entails its claim.
            edge["semantic_entailment"]="unverified"
    return extra
