"""Expose already-acquired source/effect comparison inputs, never a verdict."""
from hashlib import sha256
import json
from asrs_code_defect import app_binding, ledger_source_scope
from code_semantic_review import effect_context

SCOPE="same_app_inputs_not_execution_or_causality"


def contrast_updates(ledger,visible_refs,recent,delivered):
    """Offer all new complete visible groups, keyed by material content.

    No source reads, candidate types or rankings are created here. A source
    group comes from an explicit inventory, not from the fault label or the
    current lead. The verified application object and positive scoped effect
    must both independently exist and be in the actual model view.
    """
    visibility=set(visible_refs)
    fresh={r["ref"] for r in recent if type(r.get("ref")) is int} & visibility
    found=[]
    if not fresh:
        return {"rows":[],"omitted":0}
    rows={e["step"]:e for e in ledger.entries if e["status"]=="observed"
          and not e.get("error") and e["step"] in visibility}
    apps=sorted({e["args"]["app_name"] for e in rows.values()
                 if e["tool"]=="ListCodeFiles" and isinstance(e["args"].get("app_name"),str)
                 and e["args"]["app_name"]})
    def stable(x):
        return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(",",":"))
    for app in apps:
        binding,_=app_binding(ledger,app)
        scope=ledger_source_scope(ledger,app)
        if binding.verdict!="supported" or scope["status"]!="all_listed_sources_observed":
            continue
        sources=set(scope["source_refs"])
        listing=set(scope["listing_refs"])
        bound=set(binding.positive)
        if not sources or not listing or not bound or not sources|listing|bound<=rows.keys():
            continue
        effect=effect_context(ledger,app)
        positive=[v for v in effect.get("effects",[]) if v.get("effect_eligible") is True]
        if effect["status"]!="positive_scoped_effect" or not positive:
            continue
        refs={v["ref"] for v in positive}
        if not refs<=rows.keys() or not (sources|refs|listing|bound)&fresh or refs&sources:
            continue
        # Use source path + bytes, and typed effect content attributes,
        # not receipt numbers or delivery order, to detect material change.
        # Repeated identical reads can create multiple receipt refs for one
        # file. Keep the earliest visible representative and compare a set
        # of actual inputs; a new receipt number is not diagnostic progress.
        source_material={}
        for r in rows:
            if r in sources:
                source_material.setdefault((rows[r]["args"]["file_path"],rows[r]["observation_sha256"]),r)
        material=[app,sorted(source_material),
                  sorted({stable({k:v for k,v in effect_row.items() if k!="ref"}) for effect_row in positive}),
                  sorted({rows[r]["observation_sha256"] for r in bound})]
        key=sha256(stable(material).encode()).hexdigest()
        if key in delivered:
            continue
        found.append((key,dict(app=app,identity_refs=sorted(bound),inventory_refs=sorted(listing),
                               source_refs=sorted(source_material.values()),observed_effect_refs=sorted(refs),
                               scope=SCOPE)))
    for key,_ in found:
        delivered.add(key)
    return {"rows":[r for _,r in found],"omitted":0}
