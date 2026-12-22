"""Ordered continuation of the 37 never dispatched comparisons. No retries."""
from time import monotonic
import base64
import os
from pathlib import Path

from reconcile_blind import check, reconcile, base, BATCH, USED, FIRST, HELD, ORIGIN
from blind_node_review import digest, dump
import branch_budget as policy
import overnight_budget as budget


class ContinuationStore(base.Store):
    def __init__(self,client):
        self.client = client
        result = client.get(base.URL, params={"ref":base.BRANCH})
        result.raise_for_status()
        self.sha = result.json()["sha"]
        self.doc = base.json.loads(base64.b64decode(result.json()["content"]))


def continue_unstarted(store, bank, replies, send, record, run):
    reconcile(store.doc,store.sha,bank,replies)
    assert len(bank)==base.COUNT and BATCH==base.LIMIT and HELD==budget.REQUEST_RESERVATION
    assert digest(dump([k for k,_ in bank]))==base.PLAN
    continuation = digest(base.PLAN+":unsent-after-8:"+ORIGIN)
    assert all(b["identity"]["plan"]!=continuation for b in store.doc["batches"])
    cumulative = policy.cumulative_limit(store.doc)
    # Preserve the shared ledger's identity schema independently of the launch policy.
    identity = dict(run=run,plan=continuation,expected_arms=len(bank)-FIRST,attempt=1,limit=store.doc["limit"])
    batch = dict(identity=identity,arms=[],rows=[])
    store.doc["batches"].append(batch)
    spent = USED+HELD
    for i,(key,prompt) in enumerate(bank[FIRST:]):
        reserve = budget.REQUEST_RESERVATION
        if key!=digest(prompt) or key in {r["prompt_sha256"] for r in replies}:
            raise RuntimeError("Duplicate or unplanned request")
        if not policy.can_reserve(spent=spent, reserve=reserve, batch_limit=BATCH,
                                  prior=base.PRIOR, cumulative=cumulative):
            print("PAIRED ceiling exit before",FIRST+i+1,"total_debit",spent,"remaining",BATCH-spent,flush=True)
            break
        arm = dict(pair=[key,"blind_snapshot_comparison"], state="active")
        row = dict(arm=i,charge=reserve,settled=False)
        batch["arms"].append(arm)
        batch["rows"].append(row)
        store.commit()
        print("BLIND START", FIRST+i+1, "of", base.COUNT, flush=True)
        started = monotonic()
        try:
            result = send(model=budget.MODEL, messages=[{"role":"user","content":prompt}],
                          temperature=0,max_tokens=16384,response_format={"type":"json_object"})
        except Exception as exc:
            record(dict(prompt_sha256=key, model=budget.MODEL,status="failure",error=type(exc).__name__))
            print("BLIND STOP",type(exc).__name__,getattr(exc,"status_code",None),flush=True)
            raise RuntimeError("Reservation retained") from None
        elapsed = monotonic()-started
        choice = result.choices[0] if result.choices else None
        usage = result.usage.model_dump() if result.usage else None
        reply = dict(prompt_sha256=key,response_id=result.id,model=result.model,status="received",
                     text=choice.message.content if choice else None,elapsed=elapsed,usage=usage,
                     finish_reason=choice.finish_reason if choice else None)
        record(reply)
        charge = budget.billed_tokens(usage)
        if not result.id or not charge or result.model!=budget.MODEL:
            raise RuntimeError("Response not independently accountable")
        row.update(charge=charge,settled=True)
        arm["state"]="complete"
        store.commit()
        spent += charge
        print("BLIND ACCOUNTED",FIRST+i+1,"spent",spent,"total",base.PRIOR+spent,flush=True)
    return spent


def launch(directory):
    import httpx
    from openai import OpenAI
    samples,bank,replies = check(directory)
    if (not __debug__ or os.environ.get("GITHUB_REPOSITORY")!=budget.REPO
            or os.environ.get("GITHUB_RUN_ATTEMPT")!="1"
            or os.environ.get("GITHUB_REF")!="refs/heads/research/rca-selective-intervention-2026-12-17"
            or os.environ.get("APPROVED_PLAN")!=base.PLAN
            or not os.environ.get("RCA_API_KEY","").strip()):
        raise RuntimeError("Not the authorized plan")
    token = os.environ.pop("JOURNAL_TOKEN")
    if not token:
        raise RuntimeError("No ledger access")
    with httpx.Client(headers={"Authorization":"Bearer "+token},timeout=30,follow_redirects=False) as client, \
            OpenAI(api_key=os.environ.pop("RCA_API_KEY"),base_url=budget.ENDPOINT,
                   max_retries=0, timeout=180) as sdk, (directory/"replies.jsonl").open("a") as log:
        store = ContinuationStore(client)
        def record(reply):
            log.write(dump(reply)+"\n")
            log.flush()
            os.fsync(log.fileno())
        continue_unstarted(store, bank, replies, sdk.chat.completions.create,record,os.environ["GITHUB_RUN_ID"])



if __name__=="__main__":
    launch(Path(os.environ["RUNNER_TEMP"])/"blind")
