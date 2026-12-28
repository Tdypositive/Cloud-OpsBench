"""One-shot release binding for the explicitly approved paired CDEA plan."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx
from experiment_execution import append_event, model_accounting
from native_main_experiment import ROOT, arm_path, arm_record, report, score, verify_plan
from route_cdea_live_guard import (BRANCH, REPO, Denied, FROZEN, PLAN, GitHubCAS, Ledger,
                                         freeze_identity, gateway, quarantine_incomplete, usage_charge)
from paired_cdea_execution_preflight import CHILD_FIREWALL
from route_cdea_live_reporting import summarize
from private_trace_archive import pack
from run_development import write

WORKFLOW = ".github/workflows/rca-cdea-route-paired-authorized.yml"
ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
LIMIT = 5_000_000
DEADLINE_SECONDS = 3_600


def read(path):
    return json.loads(path.read_text())


def ensure_event():
    event=read(Path(os.environ["GITHUB_EVENT_PATH"]))
    run=os.environ.get("GITHUB_RUN_ID","")
    head=os.environ.get("GITHUB_SHA","")
    ref="refs/heads/"+BRANCH
    base=os.environ.get("CDEA_AUTHORIZED_BASE","")
    if (os.environ.get("GITHUB_REPOSITORY")!=REPO or os.environ.get("GITHUB_REF")!=ref
            or os.environ.get("GITHUB_RUN_ATTEMPT")!="1" or os.environ.get("GITHUB_EVENT_NAME")!="push"
            or not os.environ.get("GITHUB_WORKFLOW_REF","").endswith(f"/{WORKFLOW}@{ref}")
            or not re.fullmatch(r"[0-9]+",run) or not re.fullmatch(r"[0-9a-f]{40}",head)
            or not re.fullmatch(r"[0-9a-f]{40}",base) or event.get("before")!=base or event.get("after")!=head or event.get("ref")!=ref
            or event.get("forced") is not False or event.get("deleted") is not False):
        raise Denied("Not the authorized first push attempt")
    return {"plan_id":PLAN,"algorithm_revision":FROZEN,"launcher_commit":head,
            "run_id":run,"attempt":1,"cap":LIMIT,"planned":4}


def require_key(name):
    value=os.environ.pop(name,"")
    if not value or value.strip()!=value or any(c in value for c in "\r\n"):
        raise Denied("Required experiment credential missing or malformed")
    return value


def session(token,*,timeout):
    return httpx.Client(headers={"Authorization":"Bearer "+token},timeout=timeout,
                        follow_redirects=False,trust_env=False,
                        transport=httpx.HTTPTransport(retries=0))


def encryption_probe(plan,path,passphrase):
    with TemporaryDirectory(prefix="paired-archive-probe-",dir=path) as temp:
        work=Path(temp)
        root=work/"runs"
        root.mkdir()
        write(root/"plan.json",plan)
        sealed=work/"probe.gpg"
        data=pack(root,sealed,passphrase)
        if not data["encrypted"]:
            raise Denied("Encryption probe failed")
        args=["gpg","--homedir",str(work),"--batch","--no-tty","--pinentry-mode","loopback",
              "--passphrase-fd","0","--decrypt",str(sealed)]
        with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              env={"PATH":os.environ.get("PATH","/usr/bin:/bin")}) as child:
            decoded,_=child.communicate((passphrase+"\n").encode(),timeout=45)
            if child.returncode:
                raise Denied("Decryption probe failed")
        import io
        import tarfile
        with tarfile.open(fileobj=io.BytesIO(decoded),mode="r:gz") as archive:
            if json.load(archive.extractfile("plan.json"))!=plan:
                raise Denied("Encrypted probe does not round trip")


def security_preflight(plan,out,anchor):
    provider,git,passphrase=[require_key(k) for k in
        ("CDEA_PROVIDER_SECRET","CDEA_LEDGER_TOKEN","RCA_TRACE_ARCHIVE_PASSPHRASE")]
    if len(set((provider,git,passphrase)))!=3 or len(passphrase)<16:
        raise Denied("Provider, archive, and audit credentials must be independent")
    out.mkdir(exist_ok=False,mode=0o700)
    encryption_probe(plan,out,passphrase)
    with session(git,timeout=12) as client:
        if GitHubCAS(client).read()!=(0,None):
            raise Denied("An execution claim already exists; do not launch")
    # No provider client is created in preflight; no billable test request.
    write(out/"verified-preflight.json",dict(anchor,encryption_round_trip=True,prior_claim=False,provider_calls=0))
    print(json.dumps(dict(anchor,preflight="verified",provider_calls=0)),flush=True)


def worker(plan_path,case,arm,path,firewall,base,key,seconds):
    env={k:os.environ[k] for k in ("PATH","HOME","LANG","LC_ALL","TMPDIR") if k in os.environ}
    env.update(PYTHONPATH=str(firewall),RCA_API_KEY=key,RCA_CAPTURE_MODEL_PROMPTS="1",
               RCA_TEST_LABEL_ROOT=str(ROOT/"process-label"),RCA_TEST_LOOPBACK_PORT=base.split(":")[-1].split("/")[0])
    cli=ROOT/"research/rca_evidence/runtime/native_main_experiment.py"
    args=[sys.executable,"-c",('import os,runpy,sys; '
          'assert os.environ.pop("RCA_TEST_FIREWALL_INSTALLED","")=="1"; '
          'script=sys.argv.pop(1); sys.path.insert(0,os.path.dirname(script)); '
          'runpy.run_path(script,run_name="__main__")'),str(cli),"worker","--plan",str(plan_path),
          "--output",str(path),"--case",case,"--arm",arm,"--api-base",base,"--authorize-live"]
    return subprocess.run(args,cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                          timeout=seconds).returncode==0


def execute(plan,out,anchor,ledger,provider):
    if read(out/"verified-preflight.json")!=dict(anchor,encryption_round_trip=True,prior_claim=False,provider_calls=0):
        raise Denied("No verified launch preflight")
    run_root=out/"runs"
    run_root.mkdir(exist_ok=False,mode=0o700)
    write(run_root/"plan.json",plan)
    private=out/"quarantine"
    firewall=out/"firewall"
    firewall.mkdir(mode=0o700)
    (firewall/"sitecustomize.py").write_text(CHILD_FIREWALL)
    stop_reasons={}
    known_usage=[]
    deadline=time.monotonic()+DEADLINE_SECONDS

    def single_send(payload):
        if time.monotonic()+310>deadline:
            raise Denied("No time for a full provider request; retain reservation")
        response=provider.post(ENDPOINT,json=payload)
        response.raise_for_status()
        result=response.json()
        if not isinstance(result,dict):
            raise Denied("Unexpected upstream response")
        usage_charge(result)
        known_usage.append(result["usage"])
        return result

    claimed=False
    try:
        ledger.claim()
        claimed=True
        print(json.dumps(dict(anchor,ledger_claim="created",state="guarded_execution_started")),flush=True)
        for pair in freeze_identity(plan):
            if time.monotonic()+310>deadline:
                break
            case,arm=pair
            i=ledger.begin(pair)
            path=arm_path(run_root,case,arm)
            append_event(run_root,dict(event="started",case=case,arm=arm))
            reason=None
            try:
                with gateway(ledger,i,single_send) as (base,key):
                    launched=worker(run_root/"plan.json",case,arm,path,firewall,base,key,
                                    seconds=max(1,deadline-time.monotonic()))
                state=ledger.summary()["arms"][-1]["state"]
                if state!="active":
                    reason=state
                elif not launched:
                    reason="worker_failed"
                else:
                    row=arm_record(path,case,arm,plan)
                    account=(row or {}).get("model_accounting",{})
                    if (not row or row["status"]=="run_failure" or account.get("provider_stop") is not None
                            or account.get("usage_missing_requests")!=0
                            or set(account.get("status_counts",{}))!={"received"}):
                        reason="provider_or_transport_incomplete"
            except subprocess.TimeoutExpired:
                reason="execution_deadline"
            except (OSError,ValueError,KeyError,TypeError):
                reason="arm_validation_failed"

            state=ledger.summary()["arms"][-1]["state"]
            if reason is not None:
                if state=="active":
                    ledger.final(i,"execution_transport_failure")
                stop_reasons[i]=reason
                append_event(run_root,dict(event="provider_halt",case=case,arm=arm,execution_reason=reason))
                if path.is_dir():
                    quarantine_incomplete(path,private,i)
                print(json.dumps(dict(case=case,arm=arm,execution_status=reason,official_score=None)),flush=True)
                break

            ledger.final(i,"complete")
            append_event(run_root,dict(event="completed",case=case,arm=arm,status=row["status"],
                                       model_calls=row["model_calls"],tools=row["tools"]))
            print(json.dumps(dict(case=case,arm=arm,execution_status="complete",native_status=row["status"],
                                  model_calls=row["model_calls"],tools=row["tools"])),flush=True)
    finally:
        if claimed:
            budget=ledger.summary()
            budget["interruption_reasons"]={str(i):reason for i,reason in stop_reasons.items()}
            budget["provider_usage_known"]={k:sum(row[k] for row in known_usage)
                for k in ("prompt_tokens","completion_tokens","total_tokens")}
            budget["provider_usage_known"]["responses"]=len(known_usage)
            budget["provider_usage_known"]["reasoning_tokens"]=sum(row["completion_tokens_details"]["reasoning_tokens"] for row in known_usage)
            budget["provider_usage_unknown_reservations"]=budget["requests_reserved"]-len(known_usage)
            write(out/"budget-summary.json",budget)


def archive_results(plan,out,passphrase):
    run_root=out/"runs"
    private=out/"quarantine"
    meta={}
    # If the runner died after paid access but before quarantine completed, use
    # only journal-completed arms for scoring. Preserve all others encrypted.
    events=run_root/"execution_events.jsonl"
    rows=[json.loads(x) for x in events.read_text().splitlines()] if events.exists() else []
    completed={(e.get("case"),e.get("arm")) for e in rows if e.get("event")=="completed"}
    for i,pair in enumerate(freeze_identity(plan)):
        path=arm_path(run_root,*pair)
        if pair not in completed and path.is_dir():
            quarantine_incomplete(path,private,i)
    meta["completed"]=pack(run_root,out/"replay-complete.gpg",passphrase)
    if private.is_dir():
        with TemporaryDirectory(prefix="paired-quarantine-",dir=out) as temp:
            bundle=Path(temp)
            write(bundle/"plan.json",plan)
            if events.exists():
                (bundle/"execution_events.jsonl").write_bytes(events.read_bytes())
            for i,pair in enumerate(freeze_identity(plan)):
                path=private/("arm-%02d"%i)
                if path.is_dir():
                    target=arm_path(bundle,*pair)
                    target.parent.mkdir(parents=True,exist_ok=True)
                    # Only the frozen archiver's whitelisted replay files enter encryption.
                    path.rename(target)
            meta["interrupted"]=pack(bundle,out/"replay-interrupted.gpg",passphrase)
    write(out/"archive-report.json",meta)
    print(json.dumps(meta),flush=True)


def report_results(plan,out,anchor):
    sealed=read(out/"archive-report.json")
    if not sealed["completed"]["encrypted"]:
        raise Denied("Required encryption absent")
    budget=read(out/"budget-summary.json")
    if budget["plan_id"]!=PLAN or budget["execution_limit_tokens"]!=LIMIT or budget["conservative_tokens"]>LIMIT:
        raise Denied("Run accounting differs from authorization")
    run_root=out/"runs"
    events_path=run_root/"execution_events.jsonl"
    events=[json.loads(x) for x in events_path.read_text().splitlines()] if events_path.exists() else []
    original=score(ROOT,run_root)
    if original["scope"]!="official_evaluator_unchanged_native_main_traces_development_only":
        raise Denied("Official score provenance mismatch")
    diag=original["diagnostics"]
    result=summarize(plan,diag,original,events)
    states={(row["case"],arm):e["state"] for row in result["case_statuses"] for arm,e in row["arms"].items()}
    execution=[]
    for i,pair in enumerate(freeze_identity(plan)):
        found=budget["arms"][i] if i<len(budget["arms"]) else None
        if found and tuple(found["pair"])!=pair:
            raise Denied("Ledger differs from fixed order")
        execution.append(dict(case=pair[0],arm=pair[1],
            execution_status=found["state"] if found else "not_started",
            execution_reason=budget["interruption_reasons"].get(str(i)),paired_status=states[pair]))
    received=sum(x["model_accounting"]["status_counts"].get("received",0) for x in diag["runs"])
    if budget["requests_settled"]<received or budget["requests_reserved"]<budget["requests_settled"]:
        raise Denied("Native journals exceed settled durable requests")
    executed=sum(e["execution_status"]=="complete" for e in execution)
    if executed!=diag["completed"] or executed!=sealed["completed"]["complete_arms"]:
        raise Denied("Native completion, ledger, and archive counts differ")
    final=dict(anchor,complete=(executed==4),diagnoses_execution_complete=executed,
               unchanged_official_score_scope=original["scope"],outcomes=result,execution=execution,budget=budget,
               native_completed_known_input_tokens=sum(r["model_accounting"]["known_input_tokens"] for r in diag["runs"]),
               native_completed_known_output_tokens=sum(r["model_accounting"]["known_output_tokens"] for r in diag["runs"]))
    write(out/"verified-summary.json",final)
    print(json.dumps(dict(anchor,complete=final["complete"],diagnoses_execution_complete=executed,
                          scored=result["known_scored_valid_arms"],common_pairs=result["paired_common_cases"],
                          conservative_tokens=budget["conservative_tokens"],execution=execution)),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("preflight","live","archive","report"))
    parser.add_argument("--plan",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    args=parser.parse_args()
    anchor=ensure_event()
    plan=verify_plan(ROOT,read(args.plan))
    freeze_identity(plan)
    if args.mode=="preflight":
        security_preflight(plan,args.out,anchor)
    elif args.mode=="live":
        git=require_key("CDEA_LEDGER_TOKEN")
        api=require_key("CDEA_PROVIDER_SECRET")
        with session(git,timeout=15) as github, session(api,timeout=300) as provider:
            ledger=Ledger(GitHubCAS(github),plan,limit=LIMIT,run=anchor["run_id"],attempt=1)
            execute(plan,args.out,anchor,ledger,provider)
    elif args.mode=="archive":
        archive_results(plan,args.out,require_key("RCA_TRACE_ARCHIVE_PASSPHRASE"))
    else:
        report_results(plan,args.out,anchor)


if __name__=="__main__":
    os.umask(0o077)
    try:
        main()
    except Exception as exc:
        sys.exit("Guarded paired pilot failed closed: "+type(exc).__name__)
