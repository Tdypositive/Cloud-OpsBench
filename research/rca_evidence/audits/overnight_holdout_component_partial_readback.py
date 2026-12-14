"""Read the B interruption without issuing a provider call, retry or scorer."""
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from asrs_component_effect import COMPONENT_CAUSES, component_candidate
from evidence_ledger import EvidenceLedger
from native_main_experiment import ROOT
from paired_cdea_development import install_denials
from route_paid_readback import read, safe, typ

PLAN="d14d697684e3ea16ecb0473774dc0cffcaf88ed97e91bf73e7efddde1b99e2e8"
COMPLETE="7b95bdf5f5d2b262dc29eb2c92aae8f649906df7690473c4ecfcafcbbf793d13"
INTERRUPTED="4d28983945bc57d734696f9c73e70c8591a9781723ec2215bc90bd14255bd76b"
CASE="boutique/infrastructure/38"


def unpack(sealed, tmp, secret, pinned, n):
    assert sha256(sealed.read_bytes()).hexdigest()==pinned
    assert len(secret)>=16 and "\n" not in secret and "\r" not in secret
    tmp.mkdir(mode=0o700)
    archive=tmp/"trace.tar.gz"
    subprocess.run(["gpg","--homedir",str(tmp),"--batch","--no-tty","--pinentry-mode","loopback",
        "--passphrase-fd","0","--output",str(archive),"--decrypt",str(sealed)],
        input=(secret+"\n").encode(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=50)
    dest=tmp/"verified"
    dest.mkdir(mode=0o700)
    with tarfile.open(archive,"r:gz") as tar:
        members=tar.getmembers()
        assert len({m.name for m in members})==len(members)
        assert len(members)<100 and sum(m.size for m in members)<100_000_000
        for m in members:
            path=PurePosixPath(m.name)
            assert m.isfile() and not path.is_absolute() and ".." not in path.parts
            out=dest/path
            out.parent.mkdir(parents=True,exist_ok=True)
            with out.open("xb") as f:
                f.write(tar.extractfile(m).read())
    manifest=read(dest/"archive-manifest.json")
    measured={p.relative_to(dest).as_posix():sha256(p.read_bytes()).hexdigest()
              for p in dest.rglob("*") if p.is_file() and p.name!="archive-manifest.json"}
    assert measured==manifest["sha256"]
    assert manifest["complete_arms"]==n and manifest["planned_arms"]==4 and len(manifest["missing"])==4-n
    plan=read(dest/"plan.json")
    assert plan["plan_id"]==PLAN and plan["arms"]==["native_baseline","native_cdea"]
    return dest, len(measured)


def unpack_journal(folder):
    rows=[json.loads(line) for line in (folder/"model.jsonl").read_text().splitlines()]
    for i,r in enumerate(rows,1):
        assert r["round"]==i
        if "prompt" in r:
            assert r["prompt_sha256"]==sha256(r["prompt"].encode()).hexdigest()
    return rows


def status(ledger):
    nodes={e["args"].get("node_name") for e in ledger.entries if e["tool"]=="CheckNodeServiceStatus"
           and e["status"]=="observed" and e["args"].get("service_name") in COMPONENT_CAUSES.values()}
    out=[]
    for n in sorted(x for x in nodes if isinstance(x,str) and x):
        results=[]
        for cause, svc in sorted(COMPONENT_CAUSES.items()):
            c,d=component_candidate(ledger,dict(root_cause=cause,fault_object="node/"+n))
            states=d.get("instance_states",[])
            if states:
                effect=d.get("component_effect") or {}
                proof=d.get("component_discrimination") or {}
                results.append(dict(component=svc,states=states,axis=c.conditions,
                    observed_component_refs=sorted(c.binding.positive),node_function_refs=sorted(c.mechanism.positive),
                    local_pod_effect_refs=sorted(c.linkage.positive),
                    linked_pod_witnesses=len(effect.get("pod_witnesses",{})),
                    running_peer_supported=proof.get("operation_peer") in proof.get("running_witnesses",{}),
                    bounded_local_certificate=bool(d.get("bounded_discrimination"))))
        out.append(results)
    return out


def append(ledger,ref,tool,args,raw,error):
    return ledger.append(NS(step_id=ref,action_name=tool,action_input=args,observation=raw,error=error))




def check_folder(root,arm):
    folder=root/CASE/arm
    trace=read(folder/"trace.json")
    l=EvidenceLedger(trace["metadata"]["namespace"])
    traj=unpack_journal(folder)
    outcome=read(folder/"result.json")
    # Only actual admitted receipts. For the original Agent its tool
    # observations are part of the native trace; no synthetic lookup.
    if arm=="native_cdea":
        payload=read(folder/"observations.json")
        entries=read(folder/"ledger.json")
        for p,e in zip(payload,entries,strict=True):
            assert p["step"]==e["step"] and p["tool"]==e["tool"] and p["arguments"]==e["args"]
            assert sha256((p["observation"] or "").encode()).hexdigest()==e["observation_sha256"]
    else:
        payload=[dict(step=s["step_id"],tool=s["action_name"],arguments=s["action_input"] or {},
                      observation=s.get("observation"),error=s.get("error"))
                 for s in trace["steps"] if s["action_type"]=="tool"]
    tools=[]
    for p in payload:
        append(l,p["step"],p["tool"],p["arguments"],p["observation"],p["error"])
        tools.append(dict(step=p["step"],tool=p["tool"],kind=typ(p["arguments"]),receipt_status=l.entries[-1]["status"]))
    terminal=traj[-1]
    assert outcome["asrs"] is False
    if arm=="native_baseline":
        assert len(traj)==6 and all(row["status"]=="received" for row in traj) and outcome["status"]=="accept"
    else:
        assert len(traj)==2 and traj[0]["status"]=="received" and traj[1]["status"]!="received"
        assert outcome["status"]!="accept" and not outcome["predictions"]
    metrics=dict(arm=arm,case=CASE,archived_requests=len(traj),
                 received=sum(row["status"]=="received" for row in traj),
                 reported_tokens=sum(((row.get("usage") or {}).get("total_tokens") or 0) for row in traj),
                 terminal_request_status=safe(terminal["status"]),provider_status=terminal.get("provider_status"),
                 worker_seen_http_status=terminal.get("http_status") if type(terminal.get("http_status")) is int else None,
                 worker_status_source="guarded_loopback_not_a_confirmed_upstream_status",
                 error_status_code=terminal.get("status_code") if type(terminal.get("status_code")) is int else None,
                 error_meta_fields=sorted(k for k in terminal if "error" in k or "status" in k),
                 native_status=outcome["status"],observed_tools=tools,node_component_observations=status(l),
                 provider_calls=0,label_reads=0,scoring_calls=0)
    print("B_PARTIAL_TRACE "+json.dumps(metrics),flush=True)
    return metrics


def main(folder):
    install_denials(ROOT)
    with TemporaryDirectory() as tmp:
        d=Path(tmp)
        secret=os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE")
        complete,nc=unpack(folder/"replay-complete.gpg",d/"complete",secret,COMPLETE,1)
        interrupted,ni=unpack(folder/"replay-interrupted.gpg",d/"interrupted",secret,INTERRUPTED,1)
        assert not (complete/CASE/"native_cdea").exists()
        assert not (interrupted/CASE/"native_baseline").exists()
        old,new=check_folder(complete,"native_baseline"),check_folder(interrupted,"native_cdea")
        assert old["reported_tokens"]+new["reported_tokens"]==51387
        print("B_PARTIAL_PROOF "+json.dumps(dict(plan=PLAN,complete_arm_hashes=nc,interrupted_arm_hashes=ni,
             known_responses=old["received"]+new["received"],provider_reported_tokens=51387,
             unmatched_requests=1,request_reserved_but_unsettled=True,charging_on_failed_request="unknown",
             exact_upstream_failure="not_visible_in_sealed_worker_journal",provider_calls=0,label_reads=0)),flush=True)


if __name__=="__main__":
    try:
        main(Path(sys.argv[1]))
    except Exception as exc:
        import traceback
        where=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("B_PARTIAL_READBACK_ERROR "+type(exc).__name__+" "+str(where))
