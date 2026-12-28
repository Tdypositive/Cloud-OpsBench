"""Single-use frozen paired development launcher. Never retry a provider call."""
import os, sys, json, base64, subprocess, hashlib
from pathlib import Path
import httpx
import native_main_experiment as n
import overnight_budget as budget

PID = "6d2d156c8bacef1b7160f072d9391151fda4b12de1170898ba893c4c035dfdf9"
BR = "research/rca-evidence-validation-2026-12-14"
URL = "https://api.github.com/repos/Tdypositive/Cloud-OpsBench/contents/.github/rca-pilot-ledger/continuous-20261214-1953.json"
prefix = "43fed5ddbd492101d3f5c01970ebb3373d2462be"
run = os.environ["GITHUB_RUN_ID"]
tmp = Path(os.environ["RUNNER_TEMP"])
out = tmp/"diagnoses"
plan = n.verify_plan(n.ROOT,n.read(tmp/"pair"/"plan.json"))
assert plan["plan_id"] == PID and plan["code_revision"] == "5f55a2a6fc0c9a539d1eaee2347e81b69d9456b2"
pairs = [[a["case"],arm] for a in plan["assignments"] for arm in a["arms"]]
assert len(pairs)==6 and os.environ["GITHUB_RUN_ATTEMPT"]=="1"
state=tmp/"cas.json"

def identity():
    return dict(run=run,plan=PID,expected_arms=6,attempt=1,limit=doc["limit"])

def total():
    return sum(r["charge"] for b in doc["batches"] for r in b["rows"])

def check_cumulative():
    # This frozen launcher is copied alone before checkout of its pinned revision.
    if (os.environ.get("GITHUB_REPOSITORY") != "Tdypositive/Cloud-OpsBench"
            or os.environ.get("GITHUB_REF") != "refs/heads/research/rca-selective-intervention-2026-12-17"):
        if total() + budget.REQUEST_RESERVATION > doc["limit"]:
            raise RuntimeError("Shared token limit exceeded")

def commit():
    global sha
    raw=(json.dumps(doc,sort_keys=True)+"\n").encode()
    expected=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
    response=client.put(URL,json=dict(message="Record frozen selective pair usage",branch=BR,sha=sha,
        content=base64.b64encode(raw).decode()))
    print("CAS",response.status_code,"debit",total(),flush=True)
    response.raise_for_status()
    assert response.json()["content"]["sha"]==expected
    sha=expected
    state.write_text(json.dumps([sha,doc]))

def guard(actual,*,endpoint,timeout,payload):
    assert endpoint==budget.ENDPOINT and timeout==180 and payload["model"]==budget.MODEL
    assert not payload.get("stream") and payload.get("n",1)==1
    assert batch["identity"]==identity() and batch["arms"][-1]==dict(pair=pairs[i],state="active")
    assert all(r["settled"] for r in batch["rows"])
    check_cumulative()
    row=dict(arm=i,charge=budget.REQUEST_RESERVATION,settled=False)
    batch["rows"].append(row)
    commit()
    try:
        answer=actual(**payload)
    except Exception as exc:
        print("provider failure",type(exc).__name__,getattr(exc,"status_code",None),flush=True)
        raise
    charge=budget.billed_tokens(answer.usage)
    assert charge and answer.model==budget.MODEL
    row.update(charge=charge,settled=True)
    commit()
    return answer

if sys.argv[1]=="score":
    sys.path.insert(0,str(n.ROOT/"agents/cloudops_skill_agent"))
    from evaluation import evaluate_case
    import shutil
    result=n.score(n.ROOT,out)
    print("OFFICIAL",result["metrics_on_common_cases"])
    for rec in n.report(n.ROOT,out)["runs"]:
        case,arm=rec["case"],rec["arm"]
        _,family,num=case.split("/")
        folder=tmp/"evaluation"/arm/family
        (folder/num).mkdir(parents=True)
        shutil.copyfile(n.arm_path(out,case,arm)/"trace.json",folder/num/(num+".json"))
        m=evaluate_case(num,n.ROOT/"process-label/boutique"/family,folder)["metrics"]
        print("RESULT",case,arm,m["JRA"],rec["status"],rec["model_calls"],rec["tools"],rec["automatic_reads"],rec["model_accounting"]["total_tokens"])
    sys.exit(0)

client=httpx.Client(headers={"Authorization":"Bearer "+os.environ.pop("JOURNAL_TOKEN")},timeout=30,follow_redirects=False)
if sys.argv[1]=="launch":
    assert os.environ["RCA_API_KEY"].strip()
    response=client.get(URL,params={"ref":BR})
    response.raise_for_status()
    sha=response.json()["sha"]
    doc=json.loads(base64.b64decode(response.json()["content"]))
    assert sha==prefix and total()==5503646
    assert type(doc["limit"]) is int and doc["limit"] > 0
    assert not any(b["identity"]["plan"]==PID for b in doc["batches"])
    # Preserve every prior debit including both failed runs, without settlement.
    for rid in ("49328186981","50027129582"):
        prior=client.get("https://api.github.com/repos/Tdypositive/Cloud-OpsBench/actions/runs/"+rid)
        prior.raise_for_status()
        assert prior.json()["status"]=="completed" and prior.json()["conclusion"]=="failure"
    n.resume_boundary(out,plan,resume=False)
    n.bind_endpoint(out,budget.ENDPOINT,resume=False)
    doc["batches"].append(dict(identity=identity(),arms=[],rows=[]))
    commit()
    for idx,pair in enumerate(pairs):
        cmd=[sys.executable,__file__,"worker",str(idx)]
        subprocess.run(cmd,check=True,env=dict(os.environ,JOURNAL_TOKEN=client.headers["Authorization"][7:]))
    sys.exit(0)

i=int(sys.argv[2])
sha,doc=json.loads(state.read_text())
batch=doc["batches"][-1]
assert batch["identity"]==identity() and len(batch["arms"])==i and all(a["state"]=="complete" for a in batch["arms"])
case,arm=pairs[i]
print("START",i+1,case,arm,flush=True)
batch["arms"].append(dict(pair=pairs[i],state="active"))
path=n.arm_path(out,case,arm)
budget.guard=guard
n.append_event(out,dict(event="started",case=case,arm=arm))
with (tmp/"worker.log").open("a") as log:
    import contextlib
    with contextlib.redirect_stderr(log):
        n.worker(n.ROOT,plan,case,arm,path,budget.ENDPOINT)
rec=n.arm_record(path,case,arm,plan)
rows=[r for r in batch["rows"] if r["arm"]==i]
print("ARM",case,arm,rec["status"],rec["model_calls"],rec["tools"],sum(r["charge"] for r in rows),flush=True)
assert rows and len(rows)==rec["model_calls"] and all(r["settled"] for r in rows)
assert rec["status"]!="run_failure" and rec["model_accounting"]["provider_stop"] is None
batch["arms"][-1]["state"]="complete"
commit()
n.append_event(out,dict(event="completed",case=case,arm=arm,status=rec["status"],model_calls=rec["model_calls"],tools=rec["tools"]))
