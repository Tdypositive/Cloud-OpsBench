"""Synthetic exercise of the exact authorized guard; never opens a provider."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from route_cdea_live_guard import (BRANCH, REPO, Denied, FixtureCAS, GitHubCAS, Ledger,
    PLAN, RESERVE, freeze_identity, gateway, quarantine_incomplete)
from route_cdea_live_reporting import summarize
from native_main_experiment import ROOT, arm_path, arm_record, report, verify_plan
from run_development import write
from experiment_execution import model_accounting
from paired_cdea_execution_preflight import CHILD_FIREWALL, reply_fixture

SYNTHETIC_CAP=5_000_000
SYNTHETIC_CHARGE=21

def reject(f):
    try:
        f()
    except Denied:
        return
    raise AssertionError("Expected fail-closed denial")


def run_synthetic(plan,dest,firewall,*,limit,stop_index=None):
    ledger=Ledger(FixtureCAS(),plan,limit=limit,run=dest.name,attempt=1)
    ledger.claim()
    replies=[]
    def fake_send(payload):
        replies.append(payload["model"])
        return reply_fixture()
    dest.mkdir()
    write(dest/"plan.json",plan)
    rows=[]
    events=[]
    for pair in freeze_identity(plan):
        case,arm=pair
        i=ledger.begin(pair)
        path=arm_path(dest,case,arm)
        with gateway(ledger,i,fake_send) as (base,key):
            env={k:os.environ[k] for k in ("PATH","HOME","LANG","LC_ALL","TMPDIR") if k in os.environ}
            env.update(PYTHONPATH=str(firewall),RCA_API_KEY=key,
                       RCA_TEST_LABEL_ROOT=str(ROOT/"process-label"),RCA_TEST_LOOPBACK_PORT=base.split(":")[-1].split("/")[0],
                       RCA_CAPTURE_MODEL_PROMPTS="1")
            cli=ROOT/"research/rca_evidence/runtime/native_main_experiment.py"
            command=[sys.executable,"-c",('import os,runpy,sys; '
                    'assert os.environ.pop("RCA_TEST_FIREWALL_INSTALLED","")=="1"; '
                    'script=sys.argv.pop(1); sys.path.insert(0,os.path.dirname(script)); '
                    'runpy.run_path(script,run_name="__main__")'),str(cli),"worker",
                    "--plan",str(dest/"plan.json"),"--output",str(path),
                    "--case",case,"--arm",arm,"--api-base",base,"--authorize-live"]
            res=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,timeout=90)
            if res.returncode:
                # Fail with exception type only; never print prompts/tool data.
                raise RuntimeError("Synthetic native worker failed: "+res.stderr.decode().strip().splitlines()[-1].split(":")[0])
        events.append(dict(case=case,arm=arm,event="started"))
        if i==stop_index:
            # A partial native baseline trace can correctly fail arm_record
            # validation. Use the external ledger for stop provenance, not the
            # presence of partial native JSON. Preserve raw files privately.
            account=model_accounting(path/"model.jsonl")
            assert account["requests"]==1 and account["provider_stop"]==429
            assert json.loads((path/"result.json").read_text())["status"]=="run_failure"
            assert ledger.summary()["arms"][-1]["state"]=="execution_token_cap"
            quarantined=quarantine_incomplete(path,dest.parent/(dest.name+"-incomplete"),i)
            assert not path.exists() and (quarantined/"trace.json").is_file()
            events.append(dict(case=case,arm=arm,event="provider_halt",execution_reason="execution_token_cap"))
            reject(lambda:ledger.begin(pair))
            if i+1<len(ledger.order):
                reject(lambda:ledger.begin(ledger.order[i+1]))
            diagnostics=report(ROOT,dest)
            assert diagnostics["runs"]==rows and diagnostics["completed"]==i
            assert all((r["case"],r["arm"])!=pair for r in diagnostics["runs"])
            # Defensive reporting also ignores a spurious zero if supplied.
            official=dict(diagnostics=diagnostics,per_case_metrics=[
                dict(case=case,arm=arm,metrics=dict(CA=0,FA=0,JRA=0))])
            summarized=summarize(plan,diagnostics,official,events)
            status=next(x for x in summarized["case_statuses"] if x["case"]==case)["arms"][arm]
            assert status["state"]=="provider_halt" and status["official_metrics"] is None
            assert summarized["planned"]==4 and len(summarized["case_statuses"])==2
            assert summarized["paired_common_cases"]==0 and summarized["known_scored_valid_arms"]==0
            pending=sum(arm_row["state"]=="not_started" for x in summarized["case_statuses"]
                        for arm_row in x["arms"].values())
            assert pending==4-i-1
            break
        row=arm_record(path,case,arm,plan)
        assert row and row["model_calls"]==1
        rows.append(row)
        assert row["status"]=="accept" and row["model_accounting"]["status_counts"]=={"received":1}
        assert row["model_accounting"]["total_tokens"]==19
        ledger.final(i,"complete")
    delivered=4 if stop_index is None else stop_index
    meta=ledger.summary()
    assert len(replies)==meta["requests_reserved"]==meta["requests_settled"]==delivered
    assert meta["conservative_tokens"]==delivered*SYNTHETIC_CHARGE<=limit
    return {"native_workers":len(events) if stop_index is None else stop_index+1,
            "scorer_input_eligible_arms":len(rows),"interrupted_arm_excluded_not_wrong":stop_index is not None,
            "synthetic_dispatches":len(replies),"details":meta}


def test_github_cas(plan):
    """Exercise the real adapter protocol against a synthetic Contents API."""
    class RepoFixture:
        body=None
        version=0
        def get(self,url,*,params):
            assert url==f"https://api.github.com/repos/{REPO}/contents/.github/rca-pilot-ledger/{PLAN}.json"
            assert params=={"ref":BRANCH}
            if self.body is None:
                return SimpleNamespace(status_code=404)
            blob=dict(content=self.body,encoding="base64",sha=f"{self.version:040x}")
            return SimpleNamespace(status_code=200,json=lambda:blob)
        def put(self,url,*,json):
            assert url==f"https://api.github.com/repos/{REPO}/contents/.github/rca-pilot-ledger/{PLAN}.json"
            assert json["branch"]==BRANCH
            create=self.body is None
            if json.get("sha")!=(None if create else f"{self.version:040x}"):
                return SimpleNamespace(status_code=409)
            self.version+=1
            self.body=json["content"]
            return SimpleNamespace(status_code=201 if create else 200)
    repo=RepoFixture()
    store=GitHubCAS(repo)
    active=Ledger(store,plan,limit=SYNTHETIC_CAP,run="offline-persistent",attempt=1)
    assert store.read()==(0,None)
    active.claim()
    old,body=store.read()
    reject(lambda:Ledger(GitHubCAS(repo),plan,limit=SYNTHETIC_CAP,run="new-claim",attempt=1).claim())
    i=active.begin(active.order[0])
    reject(lambda:store.save(old,body))
    payload=dict(model="qwen3.8-flash",messages=[dict(role="user",content="fixture")],
                 max_tokens=4096,temperature=0.0)
    active.account(i,payload,lambda _:reply_fixture(),retry_count="0")
    active.final(i,"complete")
    assert active.summary()["requests_settled"]==1 and active.summary()["conservative_tokens"]==SYNTHETIC_CHARGE
    assert store.read()[0]==f"{5:040x}"
    return True



def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--plan",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    plan=verify_plan(ROOT,json.loads(args.plan.read_text()))
    ordered=freeze_identity(plan)
    assert len(ordered)==4
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        firewall=root/"firewall"
        firewall.mkdir(mode=0o700)
        (firewall/"sitecustomize.py").write_text(CHILD_FIREWALL)
        all_four=run_synthetic(plan,root/"all-four",firewall,limit=SYNTHETIC_CAP)
        stopped={}
        for arm in ("native_baseline","native_cdea"):
            first=next(i for i,pair in enumerate(ordered) if pair[1]==arm)
            stopped[arm]=run_synthetic(plan,root/("stop-"+arm),firewall,
                                      limit=RESERVE+first*SYNTHETIC_CHARGE-1,stop_index=first)
        cas=test_github_cas(plan)
        assert all_four["native_workers"]==4
        # A provider timeout retains the full reservation and blocks a retry.
        double=Ledger(FixtureCAS(),plan,limit=SYNTHETIC_CAP,run="timeout-fixture",attempt=1)
        double.claim()
        i=double.begin(ordered[0])
        payload=dict(model="qwen3.8-flash",messages=[dict(role="user",content="fixture")],
                     max_tokens=4096,temperature=0.0)
        def fail(_):
            raise Denied("Synthetic timeout")
        reject(lambda:double.account(i,payload,fail,retry_count="0"))
        reject(lambda:double.account(i,payload,lambda _:reply_fixture(),retry_count="0"))
        assert double.summary()["conservative_tokens"]==RESERVE
        assert double.summary()["requests_reserved"]==1 and double.summary()["requests_settled"]==0
        result=dict(plan_id=PLAN,provider_calls=0,official_cases_scored=0,cap=SYNTHETIC_CAP,
                    all_four=all_four,stop_fixtures=stopped,github_contents_cas=cas,
                    unconfirmed_response_keeps_reservation=True)
    write(args.out,result)
    print("ROUTE_GUARD "+json.dumps(result),flush=True)

if __name__=="__main__":
    main()
