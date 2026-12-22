"""Offline cutover: one pass over an explicitly frozen legacy Git blob. Never emit old rows."""
import hashlib
import json
from branch_ledger import REPO, TARGET, SELECT, LEGACY, RESERVE, digest, oid, nat, need, legacy


def project(raw,commit,blob,review_records):
    need(oid(commit,40) and oid(blob,40),"missing immutable cutoff")
    actual=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
    need(actual==blob,"incorrect source bytes")
    doc=json.loads(raw); need(type(doc["limit"]) is int and doc["limit"]==30_000_000,"unexpected legacy schema/limit")
    mapping={}
    for proof in review_records:
        key=(proof["run"],proof["plan"],proof["attempt"])
        need(proof["repo"]==REPO and proof["owner"] in (TARGET,SELECT) and oid(proof["plan"],64)
             and oid(proof["workflow_commit"],40) and oid(proof["source_blob"],40) and proof["workflow_path"].startswith(".github/workflows/")
             and proof["event"]=="push" and proof["ref"]=="refs/heads/"+proof["owner"] and oid(proof["head_sha"],40) and type(proof["attempt"]) is int and proof["attempt"]>0 and key not in mapping, "ambiguous run+plan proof")
        mapping[key]=proof
    out=dict(repo=REPO,branch=TARGET,path=LEGACY,commit=commit,blob=blob,batches=[],row_count=0,conservative_total=0,open_total=0)
    for i,batch in enumerate(doc["batches"]):
        r,p=str(batch["identity"]["run"]),batch["identity"]["plan"]
        attempt=batch["identity"].get("attempt");proof=mapping.pop((r,p,attempt),None)
        x=dict(index=i,run=r,plan=p,attempt=attempt,owner="unknown",rows=0,settled_debit=0,open_count=0,open_debit=0)
        if proof:x.update(owner=proof["owner"],workflow_commit=proof["workflow_commit"],workflow_path=proof["workflow_path"],source_blob=proof["source_blob"],binding_record=digest(proof))
        for row in batch["rows"]:
            val=row["charge"]; done=row["settled"]
            need(type(val) is int and 0<val<=RESERVE and type(done) is bool and (done or val==RESERVE),"unproven legacy charge")
            x["rows"]+=1;out["row_count"]+=1;out["conservative_total"]+=val
            if done:x["settled_debit"]+=val
            else:x["open_count"]+=1;x["open_debit"]+=val;out["open_total"]+=val
        out["batches"].append(x)
    need(not mapping,"unmatched attestation; do not activate")
    legacy(out)
    return out
