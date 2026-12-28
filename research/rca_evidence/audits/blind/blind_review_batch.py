"""Single-use development comparison. Only the explicitly authorized workflow dispatches."""
from pathlib import Path
from time import monotonic
import base64
import hashlib
import json
import os
import sys

import branch_budget as policy
import overnight_budget as budget
from blind_node_review import digest, dump, requests, freeze, audit, gap
from blind_review_scoring import summarize

FROZEN = "8c7eef2807984e1f65a61b7853cc1f5656d530b4f130a36dc636198a7fbc9c30"
PLAN = "5c4cc03789b69685c15778205e2f5990c5655a9ca8516731d9d5a7ba88be8591"
PREFIX = "9de045268b1e333788abafc025513f8e08903e5a"
BRANCH = "research/rca-evidence-validation-2026-12-14"
URL = "https://api.github.com/repos/Tdypositive/Cloud-OpsBench/contents/.github/rca-pilot-ledger/continuous-20261214-1953.json"
LIMIT, PRIOR = 3_000_000, 8_442_682
COUNT = 45


def verified(samples):
    if digest(dump(samples)) != FROZEN:
        raise ValueError("Unexpected inputs")
    bank = requests(samples)
    if len(bank)!=COUNT or digest(dump([key for key,_ in bank])) != PLAN:
        raise ValueError("Unexpected request order")
    return bank


def protect(doc, sha):
    prior = [row for b in doc["batches"] for row in b["rows"]]
    if (sha != PREFIX or len(prior)!=320 or
            sum(row["charge"] for row in prior)!=PRIOR or
            sum(not row["settled"] for row in prior)!=3 or
            any(b["identity"]["plan"]==PLAN for b in doc["batches"])):
        raise RuntimeError("Reconcile global ledger before launch")


class Store:
    def __init__(self, client):
        self.client = client
        r = self.client.get(URL,params={"ref":BRANCH})
        r.raise_for_status()
        self.sha = r.json()["sha"]
        self.doc = json.loads(base64.b64decode(r.json()["content"]))
        protect(self.doc,self.sha)

    def commit(self):
        raw = (json.dumps(self.doc, sort_keys=True)+"\n").encode()
        expected = hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
        r = self.client.put(URL,json=dict(sha=self.sha,branch=BRANCH,
            message="Account for a frozen blind comparison request",content=base64.b64encode(raw).decode()))
        r.raise_for_status()
        if r.json()["content"]["sha"] != expected:
            raise RuntimeError("Unconfirmed ledger write")
        self.sha = expected


def process(store, bank, send, record, run):
    cumulative = policy.cumulative_limit(store.doc)
    # Preserve the shared ledger's identity schema independently of the launch policy.
    identity = dict(run=run,plan=PLAN,expected_arms=COUNT,attempt=1,limit=store.doc["limit"])
    batch = dict(identity=identity,arms=[],rows=[])
    store.doc["batches"].append(batch)
    spent = 0
    for i,(key,prompt) in enumerate(bank):
        reserve = budget.REQUEST_RESERVATION
        if (i>=COUNT or key!=digest(prompt) or not policy.can_reserve(
                spent=spent, reserve=reserve, batch_limit=LIMIT, prior=PRIOR, cumulative=cumulative)):
            raise RuntimeError("Request limit or input mismatch")
        arm = dict(pair=[key,"blind_snapshot_comparison"], state="active")
        row = dict(arm=i,charge=reserve,settled=False)
        batch["arms"].append(arm)
        batch["rows"].append(row)
        store.commit()
        print("BLIND START", i+1, "of", COUNT, flush=True)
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
        print("BLIND ACCOUNTED",i+1,"spent",spent,"total",PRIOR+spent,flush=True)
    return spent


def launch(directory):
    import httpx
    from openai import OpenAI
    samples = json.loads((directory/"views.json").read_bytes())
    bank = verified(samples)
    if (not __debug__ or os.environ.get("GITHUB_REPOSITORY")!=budget.REPO
            or os.environ.get("GITHUB_RUN_ATTEMPT")!="1"
            or os.environ.get("GITHUB_REF")!="refs/heads/research/rca-selective-intervention-2026-12-17"
            or os.environ.get("APPROVED_PLAN")!=PLAN
            or not os.environ.get("RCA_API_KEY","").strip()):
        raise RuntimeError("Not the authorized plan")
    token = os.environ.pop("JOURNAL_TOKEN")
    if not token:
        raise RuntimeError("No ledger access")
    with httpx.Client(headers={"Authorization":"Bearer "+token},timeout=30,follow_redirects=False) as client, \
            OpenAI(api_key=os.environ.pop("RCA_API_KEY"),base_url=budget.ENDPOINT,
                   max_retries=0, timeout=180) as sdk, (directory/"replies.jsonl").open("x") as log:
        store = Store(client)
        def record(reply):
            log.write(dump(reply)+"\n")
            log.flush()
            os.fsync(log.fileno())
        process(store, bank, sdk.chat.completions.create,record,os.environ["GITHUB_RUN_ID"])


def report(directory):
    samples = json.loads((directory/"views.json").read_bytes())
    verified(samples)
    replies = [json.loads(s) for s in (directory/"replies.jsonl").read_bytes().splitlines()]
    sys.path.insert(0,str(gap.REPO/"agents/cloudops_skill_agent"))
    from evaluation import prediction_scores,load_ground_truth
    def judge(case,p):
        gt = load_ground_truth(gap.REPO/"process-label/boutique"/case[0], case[1])
        assert gt.get("fault_object") and gt.get("root_cause")
        return bool(prediction_scores([p],gt)["JRA"])
    summary = summarize(samples,replies,judge)
    print("BLIND usage",dump(summary["usage"]))
    for name,data in sorted(summary["results"].items()):
        print("BLIND RESULT",name,dump(data))
    (directory/"report.json").write_text(dump(summary))
    if summary["usage"]["received"]!=COUNT:
        raise RuntimeError("Incomplete responses")


if __name__=="__main__":
    from tempfile import TemporaryDirectory
    folder = Path(os.environ["RUNNER_TEMP"])/"blind"
    mode, = sys.argv[1:]
    if mode=="prepare":
        folder.mkdir(mode=0o700)
        with TemporaryDirectory() as tmp:
            samples = freeze(Path(tmp))
            verified(samples)
            (folder/"views.json").write_text(dump(samples))
            audit(Path(tmp),samples)
    elif mode=="launch":
        launch(folder)
    elif mode=="report":
        report(folder)
    else:
        raise ValueError("Unknown mode")
