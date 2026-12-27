"""One-step offline attribution. Read only the registered run's encrypted reply artifact."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import tarfile
from unittest.mock import patch

from gap_panel101 import order,inputs, fingerprint, COUNT, LIMIT, FROZEN, REPO, need, engine, digest
from branch_ledger import SELECT
import blind_event_score
from branch_ledger import paths, fold

from score_panel100 import materialize, evaluate, redact


def read_artifact(run,pid,bank,payloads):
    home=Path(paths(SELECT))
    def read(key):
        return json.loads((home/(key+".json")).read_bytes())
    act,cut,doc=map(read,("activation","opening","journal"))
    fold(doc,cut,SELECT,act["opening_sha256"])
    a,p=read("approvals/"+pid),read("plans/"+pid)
    need(a["plan"]==pid and a["study_id"]==p["study_id"]==FROZEN==fingerprint(payloads)
         and p["phase"]=="101.4" and a["batch_cap"]==LIMIT and a["calls"]==COUNT
         and a["plan_document_sha256"]==digest(p)
         and act["authorized_plans"][pid]["approval_sha256"]==digest(a),"Registration mismatch")
    with tarfile.open(Path(os.environ["RUNNER_TEMP"])/"event101.tar.gz","r:gz") as ar:
        files=[m for m in ar.getmembers() if m.name=="v2-run/replies.jsonl"]
        need(len(files)==1 and files[0].isfile() and files[0].size<100_000_000,"Reply stream unavailable")
        raw=[json.loads(line) for line in ar.extractfile(files[0])]
    with patch.object(blind_event_score,"LIMIT",LIMIT):
        return blind_event_score.reconcile(doc,a,run,bank,payloads,raw,expected=COUNT)


def cases():
    panel,bank,payloads=inputs()
    # Bind the per-run namespace through the same historical source used by the replay.
    from gap_panel101 import stage,fixture,TemporaryDirectory
    with TemporaryDirectory() as d:
        _,records=stage(Path(d))
        for row in panel:
            r=records[row["trace"]-1]
            need(r[1]==row["case"],"Case mismatch")
            row["namespace"]=fixture.read(r[0])["metadata"]["namespace"]
    return panel,bank,payloads


def main():
    with redirect_stdout(StringIO()):
        panel,bank,payloads=cases()
        from score_panel100 import order as original_order
        need(order(panel)==original_order(panel),"Crossover mismatch")
        replies,account=read_artifact(os.environ["EVENT_RUN"],os.environ["EVENT_PLAN"],bank,payloads)
        with engine(REPO) as rt:
            records=materialize(panel,replies,rt)
        frozen=digest(records)
        rows=redact(evaluate(panel,records))
    need(len(rows)==COUNT,"Missing planned rows")
    if account["settled"]==account["saved"]:
        need(sum(r.get("charged",0) for r in rows)==account["settled_tokens"],"Debit mismatch")
    print("ACCOUNT101",json.dumps(dict(account=account,frozen=frozen),sort_keys=True))
    for row in rows:
        print("ROW101",json.dumps(row,sort_keys=True,separators=(",",":")))


if __name__=="__main__":
    main()
