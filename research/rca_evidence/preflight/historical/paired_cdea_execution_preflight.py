"""Run actual frozen native workers through a synthetic no-provider gateway."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from tempfile import TemporaryDirectory

from paired_cdea_execution_guard import (BRANCH, REPO, Denied, FixtureCAS, GitHubCAS, FROZEN, Ledger,
    OLD_PLAN, PLAN, PROJECTION, RESERVE, digest, freeze_identity, gateway, quarantine_incomplete)
from paired_cdea_reporting import exercise as reporting_fixture, summarize
from native_main_experiment import (ROOT, arm_path, arm_record, envelope, make_plan, report, verify_plan)
from run_development import write
from experiment_execution import model_accounting


SYNTHETIC_CAP=5_000_000
SYNTHETIC_CHARGE=21
# The original cohort JSON bytes, including formatting/newline; the actual
# assignment order follows the original seed, verified by projection digest.
COHORT=b'''{
  "cases": [
    "boutique/startup/59",
    "boutique/scheduling/66",
    "boutique/admission/8"
  ],
  "purpose": "development_only_not_confirmatory_test",
  "schema": 1
}
'''

CHILD_FIREWALL=r'''
import os
from pathlib import Path
import sys
label_root=Path(os.environ["RCA_TEST_LABEL_ROOT"])
port=int(os.environ["RCA_TEST_LOOPBACK_PORT"])
def firewall(event,args):
    if event=="socket.connect":
        addr=args[1]
        if addr!=("127.0.0.1",port):
            raise AssertionError("External traffic forbidden in offline test")
    elif event=="socket.getaddrinfo":
        if args[0]!="127.0.0.1" or int(args[1])!=port:
            raise AssertionError("External DNS forbidden in offline test")
    elif event=="socket.sendto" or (event=="subprocess.Popen" and args[1]!=["git","-C",str(label_root.parent),"rev-parse","HEAD"]):
        raise AssertionError("Unexpected external execution in offline test")
    elif event=="open" and isinstance(args[0],(str,bytes,os.PathLike)):
        name=Path(os.fsdecode(args[0])).resolve()
        if name==label_root or name.is_relative_to(label_root):
            raise AssertionError("Reference labels forbidden in offline test")
sys.addaudithook(firewall)
try:
    (label_root/"blind-label-probe").open("rb")
except AssertionError:
    pass
else:
    raise RuntimeError("Offline label firewall not installed")
os.environ["RCA_TEST_FIREWALL_INSTALLED"]="1"
'''

def reject(f):
    try:
        f()
    except Denied:
        return
    raise AssertionError("Expected fail-closed denial")


def refreeze(out):
    cohort=json.loads(COHORT)
    from hashlib import sha256
    raw=make_plan(ROOT,cohort["cases"],cohort_digest=sha256(COHORT).hexdigest(), model="qwen3.8-flash",
                  temperature=0.0,qwen=False,settings=dict(tools=200,models=200,diagnostic_tokens=4096,
                  review_tokens=16384),seed=20261208,provider_timeout_seconds=300,
                  selected_arms=("native_baseline","native_cdea"),stateful_cdea=True)
    pairs=freeze_identity(raw)
    verify_plan(ROOT,raw)
    assert len(pairs)==6 and envelope(raw)["live_model_requests"]==0
    out.mkdir(exist_ok=False)
    write(out/"plan.json",raw)
    (out/"cohort.json").write_bytes(COHORT)
    meta=dict(old_plan_id=OLD_PLAN,plan_id=PLAN,algorithm_revision=FROZEN,
              preserved_field_projection_sha256=PROJECTION,previous_artifact_id=16668183912,
              previous_artifact_sha256="8f50c3ffbd3f03e543c647f780a0d4be43ef979e264e5e6313b4fd4242104a54",
              pairs=pairs,provider_calls=0,paid_launch_enabled=False,paid_cap_authorized=False)
    write(out/"refreeze.json",meta)
    write(out/"analysis-controls.json",dict(
        plan_id=PLAN, comparison="native_cdea minus native_baseline", primary="official Top1 JRA",
        paired_unit="case", planned_cases=3, planned_arms=6,
        analysis="Show every planned arm and reason; score only complete valid native submissions; "
                 "report paired gain/loss/same on the common scored cases, counts before percentages.",
        failure_handling="Keep exact execution_token_cap reason in the external ledger; "
                         "quarantine partial traces, leave pending arms unstarted, never retry or replace. "
                         "Do not treat transport denial or missing evidence as incorrect diagnoses.",
        partial_identification="Per-arm bounds over all 3 planned cases: "
                               "known correct/3 to (known correct+unscored)/3.",
        secondary=["official Top1 CA and FA","provider token accounting and usage coverage",
                   "native and automatic tool counts","elapsed time",
                   "admitted candidate discrimination versus receipt-bound effect"],
        inference="Mechanism-enriched development pilot, not population or ASRS evidence.",
        paid_authorized=False,test_only_cumulative_token_cap=SYNTHETIC_CAP))
    print(json.dumps(meta),flush=True)
    return raw


def reply_fixture():
    # Arbitrary labels deliberately unrelated to benchmark metadata. No scoring.
    fake={"key_evidence_summary":"Synthetic transport-contract evidence.",
          "top_3_predictions":[{"rank":i,"root_cause":"synthetic_"+str(i),"fault_object":"app/test"}
                               for i in (1,2,3)]}
    msg="Thought: Synthetic only.\nAction: Submit\nAction Input: "+json.dumps(fake)
    return dict(id="fixture-response",object="chat.completion",created=0,model="qwen3.8-flash",
                choices=[dict(index=0,message=dict(role="assistant",content=msg),finish_reason="stop")],
                usage=dict(prompt_tokens=10,completion_tokens=9,total_tokens=19,
                           completion_tokens_details=dict(reasoning_tokens=2)))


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
            assert summarized["planned"]==6 and len(summarized["case_statuses"])==3
            assert summarized["paired_common_cases"]==0 and summarized["known_scored_valid_arms"]==0
            pending=sum(arm_row["state"]=="not_started" for x in summarized["case_statuses"]
                        for arm_row in x["arms"].values())
            assert pending==6-i-1
            break
        row=arm_record(path,case,arm,plan)
        assert row and row["model_calls"]==1
        rows.append(row)
        assert row["status"]=="accept" and row["model_accounting"]["status_counts"]=={"received":1}
        assert row["model_accounting"]["total_tokens"]==19
        ledger.final(i,"complete")
    delivered=6 if stop_index is None else stop_index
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


def negative_matrix(plan):
    def new(store=None):
        return Ledger(store or FixtureCAS(),plan,limit=SYNTHETIC_CAP,run="offline-fixture",attempt=1)
    store=FixtureCAS()
    ledger=new(store)
    bad=json.loads(json.dumps(plan))
    bad["assignments"][0]["arms"].reverse()
    bad["plan_id"]=digest({k:v for k,v in bad.items() if k!="plan_id"})
    reject(lambda:Ledger(FixtureCAS(),bad,limit=SYNTHETIC_CAP,run="fixture",attempt=1))
    reject(lambda:Ledger(FixtureCAS(),plan,limit=SYNTHETIC_CAP,run="fixture",attempt=2))
    ledger.claim()
    reject(lambda:Ledger(store,plan,limit=SYNTHETIC_CAP,run="new-owner",attempt=1).claim())
    reject(ledger.claim)
    requested=[]
    def send(x):
        requested.append(x)
        return reply_fixture()
    reject(lambda:ledger.begin(("boutique/scheduling/66","native_asrs")))
    reject(lambda:ledger.begin(ledger.order[1]))
    i=ledger.begin(ledger.order[0])
    reject(lambda:ledger.begin(ledger.order[0]))
    payload=dict(model="qwen3.8-flash",messages=[dict(role="user",content="fixture")],
                 max_tokens=4096,temperature=0.0)
    for index,request,retry in ((i+1,payload,"0"),(i,payload,"1"),(i,dict(payload,n=2),"0"),
                                (i,dict(payload,model="other"),"0"),(i,dict(payload,enable_thinking=False),"0")):
        reject(lambda:ledger.account(index,request,send,retry_count=retry))
    assert not requested
    def bad_usage(_):
        return dict(reply_fixture(),usage=None)
    reject(lambda:ledger.account(i,payload,bad_usage,retry_count="0"))
    reject(lambda:ledger.account(i,payload,send,retry_count="0"))
    reject(lambda:ledger.final(i,"complete"))
    assert not requested and ledger.summary()["requests_reserved"]==1
    assert ledger.summary()["requests_settled"]==0 and ledger.summary()["conservative_tokens"]==RESERVE
    # The reservation itself must be confirmed before synthetic dispatch.
    class WriteFault(FixtureCAS):
        def save(self,expected,value):
            if value["rows"]:
                raise Denied("Synthetic ambiguous CAS response")
            super().save(expected,value)
    failure=new(WriteFault())
    failure.claim()
    index=failure.begin(failure.order[0])
    reject(lambda:failure.account(index,payload,send,retry_count="0"))
    assert not requested
    exact=Ledger(FixtureCAS(),plan,limit=RESERVE,run="exact-boundary",attempt=1)
    exact.claim()
    index=exact.begin(exact.order[0])
    def observe_confirmed_reservation(payload):
        state=exact.summary()
        assert state["requests_reserved"]==1 and state["requests_settled"]==0
        assert state["conservative_tokens"]==RESERVE
        return send(payload)
    exact.account(index,payload,observe_confirmed_reservation,retry_count="0")
    assert exact.summary()["conservative_tokens"]==SYNTHETIC_CHARGE
    reject(lambda:exact.account(index,payload,send,retry_count="0"))
    assert exact.summary()["arms"][0]["state"]=="execution_token_cap" and len(requested)==1
    return {"exact_cap_reservation_verified_before_dispatch":True,"wrong_plan_and_arm_rejected":True,"duplicate_claim_arm_and_retry_rejected":True,
            "malformed_usage_retains_reservation":True,"ambiguous_cas_prevents_dispatch":True}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    out=args.out.resolve()
    plan=refreeze(out)
    with TemporaryDirectory(prefix="paired-guard-synthetic-") as temp:
        private=Path(temp)
        (private/"sitecustomize.py").write_text(CHILD_FIREWALL)
        results=dict(all_six=run_synthetic(plan,private/"all-six",private,limit=SYNTHETIC_CAP),
                     cdea_denial=run_synthetic(plan,private/"cdea-denial",private,limit=RESERVE-1,stop_index=0),
                     baseline_denial=run_synthetic(plan,private/"baseline-denial",private,
                                      limit=RESERVE+SYNTHETIC_CHARGE-1,stop_index=1),
                     rejection_checks=negative_matrix(plan),github_contents_cas_protocol=test_github_cas(plan),
                     reducer=reporting_fixture(plan))
    sanitized=dict(plan_id=PLAN,cap_fixture_only=True,provider_calls=0,official_cases_scored=0,
                   paid_launch_enabled=False,checks=results)
    write(out/"execution-preflight.json",sanitized)
    print(json.dumps(sanitized),flush=True)


if __name__=="__main__":
    main()
