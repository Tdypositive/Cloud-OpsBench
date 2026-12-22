"""Single-use, pre-reserved dispatch for the frozen four-view development comparison."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import base64
import json
import os
from pathlib import Path
import sys
from time import monotonic

import branch_budget
from blind_factors import prepare
from blind_node_review import digest, dump
from reconcile_blind import base, extract

PLAN = "92fe78a35b919e11e247b79f84f60be4bb1ea518780158a6601a349c390dcf23"
PREFIX = "5fbe75991ff936d99758719173d8ae4b63b694d4"
LIMIT, COUNT, PRIOR = 5_000_000, 48, 10_064_602
MODEL = "qwen3.8-flash"
RESERVE = base.budget.REQUEST_RESERVATION
WORKERS = 3


class Store(base.Store):
    def __init__(self, client):
        self.client = client
        response = client.get(base.URL, params={"ref":base.BRANCH})
        response.raise_for_status()
        self.sha = response.json()["sha"]
        self.doc = json.loads(base64.b64decode(response.json()["content"]))
        rows = [r for batch in self.doc["batches"] for r in batch["rows"]]
        if (self.sha != PREFIX or len(rows) != 335 or sum(r["charge"] for r in rows) != PRIOR
                or sum(not r["settled"] for r in rows) != 4):
            raise RuntimeError("Ledger changed before first reservation")


def request(send, key, prompt):
    start = monotonic()
    try:
        answer = send(model=MODEL,messages=[{"role":"user","content":prompt}], temperature=0,
                      max_tokens=16384,response_format={"type":"json_object"})
        choice = answer.choices[0] if answer.choices else None
        return dict(prompt_sha256=key,model=answer.model,response_id=answer.id,status="received",
                    elapsed=monotonic()-start,usage=answer.usage.model_dump() if answer.usage else None,
                    text=choice.message.content if choice else None,finish_reason=choice.finish_reason if choice else None)
    except Exception as exc:
        return dict(prompt_sha256=key,model=MODEL,status="failure",error=type(exc).__name__,
                    elapsed=monotonic()-start)


def dispatch(store, bank, send, record, run, seen):
    if (len(bank)!=COUNT or len({k for k,_ in bank})!=COUNT or any(digest(p)!=k for k,p in bank)
            or any(b["identity"]["plan"]==PLAN for b in store.doc["batches"])):
        raise RuntimeError("Untrusted or repeated batch")
    cumulative = branch_budget.cumulative_limit(store.doc)
    batch = dict(identity=dict(run=run,plan=PLAN,expected_arms=COUNT,attempt=1,limit=store.doc["limit"]),
                 arms=[],rows=[])
    store.doc["batches"].append(batch)
    pending = {}
    stop = None
    # Only this thread writes the ledger. Charges include every in-flight reservation.
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        while True:
            while not stop and len(batch["rows"]) < COUNT and len(pending)<WORKERS:
                spent = sum(r["charge"] for r in batch["rows"])
                if not branch_budget.can_reserve(spent=spent,reserve=RESERVE,batch_limit=LIMIT,
                                                  prior=PRIOR,cumulative=cumulative):
                    break
                i = len(batch["rows"])
                k,p = bank[i]
                batch["arms"].append(dict(pair=[k,"blind_snapshot_comparison"],state="active"))
                batch["rows"].append(dict(arm=i,charge=RESERVE,settled=False))
                store.commit()
                print("FACTORS start",i+1,"of",COUNT,"reserved_total",spent+RESERVE,flush=True)
                pending[pool.submit(request,send,k,p)] = i
            if not pending:
                break
            ready, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in ready:
                i = pending.pop(future)
                reply = future.result()
                record(i,reply)
                charge = base.budget.billed_tokens(reply.get("usage"))
                rid = reply.get("response_id")
                if (reply["status"]!="received" or reply["model"]!=MODEL or not rid
                        or rid in seen or not charge or charge>RESERVE):
                    stop = reply.get("error","UnverifiedReceipt")
                    print("FACTORS retained",i+1,stop,flush=True)
                    continue
                seen.add(rid)
                batch["rows"][i].update(charge=charge,settled=True)
                batch["arms"][i]["state"] = "complete"
                store.commit()
                print("FACTORS settled",i+1,"charge",charge,"elapsed",round(reply["elapsed"]),flush=True)
    total = sum(r["charge"] for r in batch["rows"])
    print("FACTORS debit",total,"attempted",len(batch["rows"]),flush=True)
    if stop or len(batch["rows"]) != COUNT:
        raise RuntimeError("Partial batch. No retry. Review retained reservations or batch capacity.")
    return total


def restore_plan(folder):
    rows, bank, prior, summary = prepare(folder)
    if (summary["plan"]!=PLAN or len(bank)!=COUNT or base.budget.MODEL!=MODEL
            or RESERVE!=1_385_024 or any(k in {r["prompt_sha256"] for r in prior} for k,_ in bank)):
        raise ValueError("Frozen plan mismatch")
    return rows, bank, prior


def launch(folder):
    import httpx
    from openai import OpenAI
    if (not __debug__ or os.environ.get("GITHUB_REPOSITORY")!=base.budget.REPO
            or os.environ.get("GITHUB_REF")!=branch_budget.SELECTIVE_REF
            or os.environ.get("GITHUB_RUN_ATTEMPT")!="1" or os.environ.get("APPROVED_PLAN")!=PLAN
            or not os.environ.get("RCA_API_KEY","").strip() or not os.environ.get("JOURNAL_TOKEN")):
        raise RuntimeError("Not the approved launch")
    _, bank, prior = restore_plan(folder)
    token = os.environ.pop("JOURNAL_TOKEN")
    with httpx.Client(headers={"Authorization":"Bearer "+token},timeout=30,follow_redirects=False) as client, \
            OpenAI(api_key=os.environ.pop("RCA_API_KEY"),base_url=base.budget.ENDPOINT,
                   max_retries=0,timeout=300) as sdk:
        def record(i,reply):
            with (folder/f"answer-{i:03}.json").open("x") as out:
                out.write(dump(reply)+"\n")
                out.flush()
                os.fsync(out.fileno())
        dispatch(Store(client),bank,sdk.chat.completions.create,record,os.environ["GITHUB_RUN_ID"],
                 {r["response_id"] for r in prior if r.get("response_id")})


if __name__=="__main__":
    tmp = Path(os.environ["RUNNER_TEMP"])
    folder = tmp/"blind"
    command, = sys.argv[1:]
    if command=="verify":
        folder.mkdir(mode=0o700)
        extract(tmp/"saved.tar.gz",folder)
        restore_plan(folder)
    elif command=="launch":
        launch(folder)
    elif command=="report":
        from blind_factor_report import report
        rows,bank,prior = restore_plan(folder)
        fresh = [json.loads(p.read_bytes()) for p in sorted(folder.glob("answer-*.json"))]
        result = report(rows,prior,bank,fresh)
        (folder/"factor-results.json").write_text(dump(result))
    else:
        raise ValueError("Unexpected command")
