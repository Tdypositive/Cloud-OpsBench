"""Material identity of a narrow, reachable application-binding obligation."""
import json
from hashlib import sha256
from advisor_plan import admit_read_batch
from asrs_scheduling import observed_rows
from code_semantic_review import effect_context,scoped_service_alerts
from observation_helpers import resource_type


def stable(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(",",":"))


def binding_epoch(ledger,evaluated,proposed,registry,report):
    """Key only native identity checks, not other new or competing evidence.

    Fallback leaves broader ASRS recovery unchanged. Do not turn an absent
    path or a duplicate into an acceptance/stopping condition.
    """
    if report.get("material_competition_pending"):
        return None
    reachable=[g for g in report.get("groups",()) if g.get("state")=="reachable"]
    if not reachable or any(g.get("kind")!="local_condition" for g in reachable):
        return None
    row=next(((c,i) for c,i in evaluated if c.identity==proposed and c.scope=="snapshot"),None)
    if row is None:
        return None
    candidate,info=row
    if (info.get("validator")!="snapshot_code_defect_context"
            or info.get("next_check_obligations")!=["B"]
            or candidate.conditions.get("B")!="unknown"
            or any(candidate.conditions.get(k)!="unknown" for k in "MLX")):
        return None
    target=proposed.partition("@")[2]
    if not target.startswith("app/") or not target[4:] or not ledger.namespace:
        return None
    app=target[4:]
    wants=info.get("next_checks") or []
    available,_=admit_read_batch(wants,ledger,registry)
    if not available:
        return None
    seen={e["step"]:(e,raw) for e,raw in observed_rows(ledger)}
    keys=[]
    for signature,(wire,bases) in available.items():
        args=wire.arguments
        if wire.tool=="GetAppYAML":
            if args.get("app_name")!=app:
                return None
        elif wire.tool=="DescribeResource":
            if (resource_type(args)!="deployments" or args.get("name")!=app
                    or args.get("namespace")!=ledger.namespace):
                return None
        else:
            return None
        anchor_bytes=set()
        for ref in bases:
            if ref not in seen:
                return None
            entry,raw=seen[ref]
            if entry["tool"]=="ListCodeFiles" and entry["args"].get("app_name")==app:
                anchor_bytes.add(stable(["same_app_inventory",entry["observation_sha256"]]))
            elif entry["tool"]=="GetAlerts":
                scoped=scoped_service_alerts(raw,app)
                if not scoped or not scoped["rows"]:
                    return None
                # Do not rearm on edits to another application's alert rows.
                local=[a for a,_ in scoped["rows"]]
                anchor_bytes.add(stable(["same_app_aggregate_context",sorted(stable(a) for a in local)]))
            else:
                return None
        if not anchor_bytes:
            return None
        keys.append(stable([signature,sorted(anchor_bytes)]))
    effect=effect_context(ledger,app)
    content=sorted({stable({k:v for k,v in e.items() if k!="ref"}) for e in effect.get("effects",[])})
    return sha256(stable(["identity_only_v1",ledger.namespace,target,sorted(keys),
                         effect["status"],content]).encode()).hexdigest()
