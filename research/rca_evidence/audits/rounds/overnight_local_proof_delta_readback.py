"""Probe local certificate changes from frozen receipts; no diagnostic policy changes."""
from contextlib import redirect_stdout
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from adapters import engine
from asrs_bounded import bounded_certificate
from asrs_proof import normalize_validated_proof
from asrs_snapshot import evaluate_snapshot_candidates
from cdea_route_inventory import add_missing_route_candidates
from evidence_ledger import EvidenceLedger
from native_main_experiment import ROOT
from overnight_pair_readback import emit, inspect
from paired_cdea_development import install_denials
from route_paid_readback import read
import route_paid_readback as archive

SEALED="c6d43194471f02b4fe5a6b840048fb26b705e9848e3ec7182de3648d795b7235"
PLAN="fd9e02f6ac0d8007a13f4a8b78ee6dc7a97475cf679f7272a39f24d599c95d03"
FROZEN="4b1a49f1294c86921dd746202783fb6b9a15eadc"
CASES=["boutique/admission/17","boutique/admission/21"]


def append(ledger, row):
    ledger.append(NS(step_id=row["step"], action_name=row["tool"], action_input=row["arguments"],
                     observation=row["observation"], error=row["error"]))


def proofs(ledger,runtime,rules):
    observed=evaluate_snapshot_candidates(ledger,[],runtime.component,rules,observable=True)
    observed=add_missing_route_candidates(observed,ledger,runtime.component,rules)
    usable={e["step"] for e in ledger.entries if e["status"]=="observed"}
    result={}
    for candidate, info in observed:
        cert=bounded_certificate(candidate,info)
        p=normalize_validated_proof(candidate,info,cert)
        if p is None or not p.locally_sufficient or not p.coverage<=usable:
            continue
        # Preserving a proof after the same information was returned under
        # new receipt IDs is not a new finding. Receipt IDs remain visible
        # in source attribution only, not in the semantic fingerprint.
        key=(candidate.identity,p.scope_key,p.domain)
        semantic=(tuple((o.rival,o.predicate) for o in p.obligations),tuple(sorted(p.outside_domain)))
        assert key not in result
        result[key]=dict(refs=sorted(p.coverage),global_x=p.global_exclusion,
                         witness_predicates=len(p.obligations),semantic=semantic,
                         local_qualification_only=True)
    return result


def obtained(before, after, ref):
    return {k:row for k,row in after.items() if ref in row["refs"]
            and (k not in before or row["semantic"]!=before[k]["semantic"])}


def check_controls(rows,idx,new,build,runtime,rules):
    receipt=rows[idx]
    old=build(rows[:idx])
    before=proofs(old,runtime,rules)
    assert all(k not in before or v["semantic"]!=before[k]["semantic"] for k,v in new.items())
    assert set(new).isdisjoint(obtained(before,before,receipt["step"]))
    failed=receipt|{"observation":"","error":"synthetic_non-observation"}
    foreign=receipt|{"arguments":receipt["arguments"]|{"namespace":"synthetic-foreign-namespace"}}
    for alternate in (failed,foreign):
        ledger=build(rows[:idx]+[alternate])
        assert not (new.keys() & obtained(before,proofs(ledger,runtime,rules),receipt["step"]).keys())
    duplicate_id=max(abs(r["step"]) for r in rows if isinstance(r["step"],int))+1
    duplicate=receipt|{"step":duplicate_id}
    actual=proofs(build(rows[:idx+1]),runtime,rules)
    replay=proofs(build(rows[:idx+1]+[duplicate]),runtime,rules)
    duplicates=obtained(actual,replay,duplicate_id)
    assert not (new.keys() & duplicates.keys())
    return dict(predecessor_proof_not_yet_present=True,missing_or_failed_read_does_not_create=True,
                foreign_namespace_does_not_create=True,repeated_same_receipt_body_does_not_count_again=True)


def assess(root,case,arm,runtime,rules):
    p=root/case/arm
    t=read(p/"trace.json")
    result=read(p/"result.json")
    online=result.get("online_evidence") or {}
    if arm=="native_baseline":
        rows=[dict(step=s["step_id"],tool=s["action_name"],arguments=s["action_input"] or {},
                   observation=s.get("observation"),error=s.get("error"))
              for s in t["steps"] if s["action_type"]=="tool"]
        frames=[]
    else:
        rows=read(p/"observations.json")
        frames=online["frames"]
        assert len(frames)==len(t["steps"])
        for r,e in zip(rows,read(p/"ledger.json"),strict=True):
            assert r["step"]==e["step"] and r["tool"]==e["tool"]
            assert sha256((r["observation"] or "").encode()).hexdigest()==e["observation_sha256"]
    ns=t["metadata"]["namespace"]
    def build(rows):
        l=EvidenceLedger(ns)
        for row in rows:
            append(l,row)
        return l
    ledger=EvidenceLedger(ns)
    before={}
    events=[]
    existing={a["ref"]:a["effect"]["outcome"] for a in online.get("state",{}).get("A",[])}
    cited={ref for x in online.get("semantic_use",[]) for ref in x["cited_cdea_refs"]}
    for i,r in enumerate(rows):
        append(ledger,r)
        after=proofs(ledger,runtime,rules)
        new=obtained(before,after,r["step"])
        if new:
            event=dict(ref=r["step"],tool=r["tool"],existing_effect=existing.get(r["step"]),
                       automatic=r["step"]<0,proofs=[dict(cause=key[0].partition("@")[0],domain=key[2],
                           covered_refs=v["refs"],global_x=v["global_x"],witness_predicates=v["witness_predicates"],
                           local_qualification_only=True) for key,v in new.items()])
            if frames:
                event["first_prompt_that_can_see_receipt"]=next((j for j,f in enumerate(frames,1) if f["prefix"]>=i+1),None)
                event["cited"]=r["step"] in cited
                event["already_has_creation_contrast"]=any(
                    '"captured_creation_time_contrast"' in f.get("projection","")
                    and f["prefix"]>=i+1 for f in frames)
            # Namespace mutation is a control for namespace-bound K8s
            # receipts; node service reads can legitimately be cluster scoping.
            if r["arguments"].get("namespace")==ns:
                event["controls"]=check_controls(rows,i,new,build,runtime,rules)
            events.append(event)
        before=after
    emit("LOCAL_PROOF_DELTA",case=case,arm=arm,timeline_receipts=len(rows),events=events,
         offline_only=True,provider_calls=0,label_reads=0,algorithm_changed=False)


def main(path):
    install_denials(ROOT)
    archive.SEALED_SHA=SEALED
    with TemporaryDirectory() as d:
        root=archive.unpack(path,Path(d),os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE"))
        plan=read(root/"plan.json")
        assert plan["plan_id"]==PLAN and plan["code_revision"]==FROZEN
        assert plan["arms"]==list(archive.ARMS) and sorted(i["case"] for i in plan["assignments"])==CASES
        from contextlib import redirect_stdout
        import io
        with redirect_stdout(io.StringIO()):
            cm=engine(ROOT)
            runtime=cm.__enter__()
        try:
            rules=runtime.component.load_rules()
            for case in CASES:
                for arm in archive.ARMS:
                    assess(root,case,arm,runtime,rules)
        finally:
            cm.__exit__(None,None,None)


if __name__=="__main__":
    try:
        main(Path(sys.argv[1]))
    except Exception as exc:
        import traceback
        where=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("LOCAL_PROOF_DELTA_ERROR "+type(exc).__name__+" "+str(where))
