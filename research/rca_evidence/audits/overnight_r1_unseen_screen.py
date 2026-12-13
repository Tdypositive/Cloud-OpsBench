"""Reproduce a label-blind, opportunity-stratified two-pair development cohort.

Read only frozen native observation caches, not labels, scores, outcomes,
historical candidate rankings, or raw unobserved incident data. This code is
an experimental selection audit, never imported by the diagnostic runtime.
"""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import re

from asrs_component_effect import listed_pods, node_ready, pod_effect, state
from asrs_creation_certificate import DIMENSIONS, rejection, value
from asrs_quota_context import description, inventory
from asrs_snapshot import event_age_interval, latest_observed
from asrs_workload import top_field
from observation_helpers import named
from paired_cdea_development import install_denials

NS="boutique"
SEED="COB-R1-v1|20261214|"
DATA_REV="af12c6bbde71cbf618d48f9d7ffcd7454e0b520f"
EXCLUDE={ "admission": (4,8,9,12,13,41), "infrastructure": (1,9,10,20,30,40)}
DIGEST="b5e9acd8c3f80f3221b0b759579c9d02882f03ec3d867da7d49408e37be1e01e"
SELECTED={"same_rs":"boutique/admission/17","cross_rs":"boutique/admission/21",
          "infra_containerd":"boutique/infrastructure/3","infra_kubelet":"boutique/infrastructure/38"}


def keys(cache):
    for name, raw in cache.items():
        if not isinstance(raw,str):
            continue
        t, stop, key=name.partition(":")
        if t in {"DescribeResource","GetResources","CheckNodeServiceStatus"} and stop:
            a=json.loads(key)
            if isinstance(a,dict):
                yield t,a,raw


def describes(rows,kind):
    ans={}
    for t,a,raw in rows:
        if t!="DescribeResource" or a.get("resource_type")!=kind or a.get("namespace")!=NS or not a.get("name"):
            continue
        obj=a["name"]
        same=(top_field(raw,"Name")==obj) if kind=="nodes" else named(raw,NS,obj)
        if same:
            ans.setdefault(obj,set()).add(raw)
    return {obj:next(iter(raws)) for obj,raws in ans.items() if len(raws)==1}


def account_of(raw):
    found=re.findall(r"(?m)^[ \t]+Service Account:[ \t]*([a-z0-9.-]+)[ \t]*$",raw)
    return found[0] if len(found)==1 else None


def displayed_rejections(raw,account):
    for line in raw.splitlines():
        if not re.match(r"\s*Warning\s+FailedCreate\s+",line):
            continue
        matches=[signature for cause in DIMENSIONS if (signature:=rejection(line,cause)) is not None]
        age=event_age_interval(line)
        acct=(account and re.search(
            rf'service account {NS}/{re.escape(account)}:\s+serviceaccount "{re.escape(account)}" not found\s*$',line))
        yield dict(last_displayed_age_seconds=age, account=bool(acct),
                   signature=matches[0] if len(matches)==1 else None)


def admits(rows):
    dep=describes(rows,"deployments")
    rs=describes(rows,"replicasets")
    accounts=describes(rows,"serviceaccounts")
    named_quota=describes(rows,"resourcequota")
    quotas=[raw for t,a,raw in rows if t=="GetResources" and a.get("namespace")==NS
            and a.get("resource_type")=="resourcequota"
            and not any(a.get(k) for k in ("name","label_selector","field_selector","output_wide","show_labels","output_yaml"))]
    if len(quotas)!=1 or (table:=inventory(quotas[0])) is None or len(table)!=1:
        return None
    bindings={}
    for name, body in dep.items():
        active=(top_field(body,"NewReplicaSet") or "").split()
        acct=account_of(body)
        if (not active or active[0] not in rs or not acct
                or top_field(rs[active[0]],"Controlled By")!="Deployment/"+name
                or account_of(rs[active[0]])!=acct):
            continue
        text=rs[active[0]]
        r=re.fullmatch(r"(\d+) current / (\d+) desired",top_field(text,"Replicas") or "")
        if r:
            bindings[name]=(active[0],acct,[int(n) for n in r.groups()],
                            list(displayed_rejections(text,acct)))
    incident=[(name,rows) for name,rows in bindings.items()
              if rows[2][0]<rows[2][1] and re.search(r"\bReplicaFailure\s+True\s+FailedCreate\b",dep[name])]
    if len(incident)!=1:
        return None
    name,(active,acct,counts,events)=incident[0]
    if acct not in accounts or not events:
        return None
    recent=latest_observed(events)
    signatures=[r["signature"] for r in recent]
    if not signatures or not signatures[0] or any(s!=signatures[0] for s in signatures):
        return None
    sig=signatures[0]
    q,dim=sig["quota"],sig["dimension"]
    qraw=named_quota.get(q)
    if not qraw or set(table)!={q} or set(table[q])!={dim} or description(qraw,NS,q)!=table[q]:
        return None
    if [str(value(x,dim).normalize()) for x in table[q][dim]]!=[sig["used"],sig["hard"]]:
        return None
    older=[e for e in events if e["account"]]
    if older:
        if all(e["definitely_older_than_an_observed_rejection"] for e in older):
            return "same_rs"
        return None
    if any(r["last_displayed_age_seconds"] is None for r in recent):
        return None
    foreign=[e for k,(rs_name,other,_,related) in bindings.items()
             if k!=name and rs_name!=active and other!=acct
             for e in related if e["account"] and e["last_displayed_age_seconds"] is not None]
    return ("cross_rs" if foreign and all(
        e["last_displayed_age_seconds"][0] > max(r["last_displayed_age_seconds"][1] for r in recent)
        for e in foreign) else None)


def component(rows):
    nodes=describes(rows,"nodes")
    pods=describes(rows,"pods")
    observations={}
    for t,a,raw in rows:
        if t=="CheckNodeServiceStatus" and a.get("service_name") in ("containerd","kubelet"):
            node,svc=a.get("node_name"),a["service_name"]
            observations.setdefault((node,svc),set()).add(state(raw,node,svc))
    scoped=[]
    for node, body in nodes.items():
        for svc, peer in (("containerd","kubelet"),("kubelet","containerd")):
            if (observations.get((node,svc))!={"stopped"} or observations.get((node,peer))!={"running"}
                    or not node_ready(body,svc)):
                continue
            if any(p in pods and pod_effect(pods[p],svc,NS,p,node) for p in listed_pods(body,NS)):
                scoped.append(svc)
    return "infra_"+scoped[0] if len(scoped)==1 else None


def main(root,out):
    install_denials(root)
    pools={k:[] for k in SELECTED}
    checked={}
    for family, screen in (("admission",admits),("infrastructure",component)):
        checked[family]=dict(count=0,excluded=0)
        prefix=root/"benchmark"/NS/family
        for folder in sorted(prefix.iterdir()):
            if not folder.name.isdecimal() or not (folder/"tool_cache.json").is_file():
                continue
            checked[family]["count"]+=1
            if int(folder.name) in EXCLUDE[family]:
                checked[family]["excluded"]+=1
                continue
            path=folder/"tool_cache.json"
            if path.stat().st_size>20_000_000:
                raise ValueError("Unexpected benchmark cache length")
            cohort=screen(tuple(keys(json.loads(path.read_bytes()))))
            if cohort:
                pools[cohort].append(f"{NS}/{family}/{folder.name}")
    digest=sha256(json.dumps(pools,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    selection={family:min(items,key=lambda c:sha256((SEED+c).encode()).hexdigest()) for family,items in pools.items()}
    # Any disagreement means stop and independently reconcile; it is not a
    # license to substitute a candidate after seeing a result.
    print("HOLDOUT_SCREEN "+json.dumps(dict(pools=pools,hash=digest,selection=selection,checked=checked,
          label_reads=0,scoring_calls=0,provider_calls=0)),flush=True)
    assert digest==DIGEST and selection==SELECTED
    plan=dict(seed=SEED,observation_revision=DATA_REV,exclusions=EXCLUDE,selection=selection,
        eligible_pools=pools,eligible_digest=digest,checked=checked,
        paired_minibatches=[["boutique/admission/17","boutique/admission/21"],
                            ["boutique/infrastructure/3","boutique/infrastructure/38"]],
        no_replacement_after_results=True,each_case_arms=["native_baseline","native_cdea"],
        disclaimer="Development cohort selected on permitted observation opportunity, not blind population sampling or score.")
    out.write_text(json.dumps(plan,indent=2,sort_keys=True)+"\n")


if __name__=="__main__":
    p=ArgumentParser()
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    main(args.root.resolve(),args.out)
