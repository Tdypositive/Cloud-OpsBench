"""Audit the sealed pair, separating availability from receipt-level activation."""
from collections import Counter
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from asrs_workload import service_port, top_field
from cdea_endpoint_discovery import inventory_map
from cdea_route_continuation import TRIGGER, _probe
from cdea_selector_context import _template, _labels
from overnight_pair_readback import inspect, emit
from route_paid_readback import read, safe, typ
import route_paid_readback as archive

FROZEN = "d9db19ba78a29b634fecb31e8ba401ecc220e086"
PLAN = "d38b0ac04ce5d991f406f51d1bc81613f6653231c5a10597052b312c14dd5314"
SEALED = "81bd57ecf4790d2ca272cd7c11ef2a5150625f586d79b9414359820dd2c0d9f5"
CASES = ["boutique/service/25","boutique/service/53"]


def assess(folder,case,arm):
    steps=read(folder/"trace.json")["steps"]
    result=read(folder/"result.json")
    online=result.get("online_evidence") or {}
    rows=read(folder/"observations.json") if online else [
        dict(step=s.get("step_id",i),tool=s["action_name"],arguments=s["action_input"],observation=s.get("observation"))
        for i,s in enumerate(steps,1) if s["action_type"]=="tool" and not s.get("error")]
    details={}
    wide,service_lists,service_details=[],[],[]
    for row in rows:
        ref,tool,args,raw=row["step"],row["tool"],row["arguments"],row["observation"] or ""
        if not isinstance(args,dict) or not isinstance(raw,str):
            continue
        kind=typ(args)
        name=args.get("name")
        ns=args.get("namespace")
        if tool=="GetResources":
            if kind=="pods" and not name and not args.get("label_selector") and not args.get("field_selector"):
                wide.append(dict(ref=ref,wide_flag=args.get("output_wide") is True,
                                 full_wide_valid=bool(inventory_map(raw))))
            if kind=="services":
                service_lists.append(dict(ref=ref,detail_requested=bool(name),table="PORT(S)" in raw,
                                           selector="SELECTOR" in raw))
        elif tool=="DescribeResource" and kind in ("services","deployments") and name and ns:
            if top_field(raw,"Name")!=name or top_field(raw,"Namespace")!=ns:
                continue
            details.setdefault((ns,name),{}).setdefault(kind,[]).append((ref,raw))
            if kind=="services":
                ep=top_field(raw,"Endpoints")
                service_details.append(dict(ref=ref,port_contract=bool(service_port(raw)),
                    endpoint_field="missing" if ep is None else "empty" if ep in ("","<none>") else "populated"))
    comparisons=[]
    for group in details.values():
        if len(group)!=2 or any(len(v)!=1 for v in group.values()):
            continue
        sr,sv=group["services"][0]
        dr,dep=group["deployments"][0]
        route=service_port(sv)
        probe=_probe(dep)
        selector=_labels(top_field(sv,"Selector") or "")
        template=_template(dep)
        comparisons.append(dict(service_ref=sr,deployment_ref=dr,
            differs=(route[1:]!=probe if route and probe else None),
            selector_template_match=(selector.items()<=template.items() if template and selector else None)))
    occurrences=[]
    if online:
        for d in read(folder/"advice.json"):
            if d.get("trigger")!=TRIGGER:
                continue
            receipt=(d.get("read") or {}).get("receipt") or {}
            ref=receipt.get("step")
            actual=[c["condition"] for a in online["state"]["A"] if ref==a["ref"] for c in a["effect"]["attributed"]]
            occurrences.append(dict(source=d["source_step"],status=safe(d["status"]),basis=d["route_basis_refs"],
                    returned_ref=ref,visible_at=[f["step"] for f in online["semantic_shadow"]["frames"] if ref in f["visible_refs"]],
                    changes=sorted(set(actual))))
    emit("ROUTE_AVAILABILITY",case=case,arm=arm,wide_inventory=wide,service_inventories=service_lists,
         service_details=service_details,comparisons=comparisons,conditional_attempts=occurrences,
         verified_contrasts=[i for i,f in enumerate(online.get("frames",()),1)
                             if '"verified_local_route_comparison":' in f["projection"]])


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
