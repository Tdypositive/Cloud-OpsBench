"""Audit the sealed pair, separating availability from receipt-level activation."""
from collections import Counter
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from asrs_workload import top_field
from asrs_snapshot import event_age_interval
from cdea_online_state import MARKER
from cdea_creation_contrast import KEY, TRIGGER
from observation_helpers import named
from asrs_quota_context import inventory
import json
from overnight_pair_readback import inspect, emit
from route_paid_readback import read, safe, typ
import route_paid_readback as archive

FROZEN = "4b1a49f1294c86921dd746202783fb6b9a15eadc"
PLAN = "fd9e02f6ac0d8007a13f4a8b78ee6dc7a97475cf679f7272a39f24d599c95d03"
SEALED = "c6d43194471f02b4fe5a6b840048fb26b705e9848e3ec7182de3648d795b7235"
CASES = ["boutique/admission/17","boutique/admission/21"]


def assess(folder,case,arm):
    steps=read(folder/"trace.json")["steps"]
    result=read(folder/"result.json")
    online=result.get("online_evidence") or {}
    rows=read(folder/"observations.json") if online else [
        dict(step=s.get("step_id",i),tool=s["action_name"],arguments=s["action_input"],observation=s.get("observation"))
        for i,s in enumerate(steps,1) if s["action_type"]=="tool" and not s.get("error")]
    usable={e["step"] for e in read(folder/"ledger.json") if e["status"]=="observed" and not e.get("error")} if online else {
           r["step"] for r in rows if r["observation"]}
    from re import fullmatch
    deployment={}
    replica=[]
    accounts=[]
    account_inventory=[]
    quota_refs=[]
    for row in rows:
        ref,tool,args,raw=row["step"],row["tool"],row["arguments"],row["observation"]
        if ref not in usable or not isinstance(args,dict) or not isinstance(raw,str):
            continue
        kind=typ(args)
        name=args.get("name")
        ns=args.get("namespace")
        if not isinstance(ns,str) or not ns:
            continue
        if tool=="GetResources" and kind in ("resourcequota","resourcequotas") and not name and not args.get("label_selector"):
            quota_refs.append(dict(ref=ref,role="captured_quota_inventory",valid_display=bool(inventory(raw))))
            continue
        if (tool=="GetResources" and kind in ("serviceaccount","serviceaccounts","sa") and not name
                and not any(args.get(k) for k in ("label_selector","field_selector"))):
            first=raw.splitlines()[0].split() if raw else []
            account_inventory.append(dict(ref=ref,role="captured_inventory_not_named_detail",
                                          valid_display=first[:2]==["NAME","SECRETS"]))
            continue
        if tool!="DescribeResource" or not name or not named(raw,ns,name):
            continue
        if kind=="deployments":
            active=fullmatch(r"(\S+) \((\d+)/(\d+) replicas created\)",top_field(raw,"NewReplicaSet") or "")
            if active and int(active[2])<int(active[3]) and "FailedCreate" in raw:
                deployment.setdefault((ns,name),[]).append((ref,active[1],int(active[3])))
        elif kind=="replicasets":
            parent=top_field(raw,"Controlled By") or ""
            counts=fullmatch(r"(\d+) current / (\d+) desired",top_field(raw,"Replicas") or "")
            if parent.startswith("Deployment/") and counts:
                replica.append((ref,ns,parent.removeprefix("Deployment/"),name,tuple(map(int,counts.groups())),raw))
        elif kind in ("serviceaccount","serviceaccounts"):
            accounts.append(dict(ref=ref,role="named_account_capture_identity",lookup_observed=True))
        elif kind in ("resourcequota","resourcequotas"):
            quota_refs.append(dict(ref=ref,role="named_quota_description",valid_display="Used" in raw and "Hard" in raw))
    anchors=[]
    for ref,ns,name,rs,counts,raw in replica:
        d=deployment.get((ns,name),[])
        if len({item[1:] for item in d})!=1 or d[0][1:]!=(rs,counts[1]) or counts[0]>=counts[1]:
            continue
        old,new=[],[]
        for line in raw.splitlines():
            times=event_age_interval(line)
            if times:
                if "looking up service account" in line and "not found" in line:
                    old.append(times)
                if "exceeded quota:" in line:
                    new.append(times)
        anchors.append(dict(deployment_ref=d[0][0],replicaset_ref=ref,account_age_rows=old,quota_age_rows=new,
                            distinct_last_occurrence=bool(old and new and all(x[0]>min(v[1] for v in new) for x in old)),
                            scope="raw_display_before_candidate_validation"))
    actual=[]
    projections=[]
    if online:
        entries={e["step"]:e for e in read(folder/"ledger.json")}
        for i,f in enumerate(online["frames"],1):
            payload=f["projection"]
            if MARKER not in payload:
                continue
            view=json.loads(payload.split(MARKER,1)[1].splitlines()[0]).get(KEY)
            if view:
                assert set(view["refs"])<=usable and len(view["refs"])>=2
                assert all(o[0]>n[1] for o in view["older_last_displayed_age_seconds"]
                       for n in view["newer_last_displayed_age_seconds"])
                projections.append(dict(round=i,refs=view["refs"],current_account_supported=view["account_observed_at_capture"],
                    quota_display_matches=view["current_displayed_quota_matches_rejection"],limits=view["limits"]))
        cited={r for f in online["semantic_use"] for r in f["cited_cdea_refs"]}
        for record in read(folder/"advice.json"):
            if record.get("trigger")!=TRIGGER:
                continue
            e=(record.get("read") or {}).get("receipt") or {}
            ref=e.get("step")
            if ref is not None:
                assert entries[ref]==e
            actual.append(dict(stage=record["next_context"],received=ref,status=safe(record["status"]),basis=record["creation_basis_refs"],
                visible_at=[f["step"] for f in online["semantic_shadow"]["frames"] if ref in f["visible_refs"]],
                cited=ref in cited if ref is not None else False))
    emit("CREATION_TRACE",case=case,arm=arm,raw_scoped_anchors=anchors,account_capture_refs=accounts,
         account_inventory_refs=account_inventory,quota_read_refs=quota_refs,verified_capture_comparisons=projections,automatic=actual,
         inference_limit="trace_exposure_and_structured_citation_do_not_prove_causal_adoption")

def main():
    archive.SEALED_SHA=SEALED
    with TemporaryDirectory() as directory:
        root=archive.unpack(Path(sys.argv[1]),Path(directory),os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE"))
        plan=read(root/"plan.json")
        assert plan["plan_id"]==PLAN and plan["code_revision"]==FROZEN
        assert plan["arms"]==list(archive.ARMS) and sorted(r["case"] for r in plan["assignments"])==CASES
        total=Counter()
        for case in CASES:
            ids={}
            for arm in archive.ARMS:
                total.update(inspect(root,case,arm,ids))
                assess(root/case/arm,case,arm)
        emit("NIGHT_PROOF",revision=FROZEN,plan=PLAN,manifest_hashes=len(read(root/"archive-manifest.json")["sha256"]),
             provider_calls=0,label_reads=0,all_turns_verified=True,total_tokens=total["all_tokens"])


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        where=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("Route readback failed: "+type(exc).__name__+" "+str(where))
