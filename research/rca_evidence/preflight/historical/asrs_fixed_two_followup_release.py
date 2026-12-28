"""Two artifact-pinned ASRS requests; no returned tool is ever executed."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from native_main_experiment import ROOT,verify_plan
from route_cdea_authorized_live import ensure_event,require_key,session,ENDPOINT
from route_cdea_live_guard import PLAN,GitHubCAS,Denied,allow,freeze_identity
from night_journal import SharedStore,NightLedger,CAP
from night_anchor import PRIOR

def read(path):
    return json.loads(path.read_bytes())

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()

def gpg(crypto):
    return ["gpg","--homedir",str(crypto),"--batch","--no-tty","--pinentry-mode","loopback","--passphrase-fd","0"]

def packet_set(folder,archive_secret):
    plan=verify_plan(ROOT,read(folder/"plan.json"))
    order=freeze_identity(plan)
    proof=read(folder/"followup-proof.json")
    assert plan["plan_id"]==proof["plan"]==PLAN and proof["prior"]==PRIOR and proof["provider_calls"]==0
    assert plan["arms"]==["native_cdea_asrs"] and len(order)==2
    sealed=folder/"asrs-payloads.gpg"
    assert hashlib.sha256(sealed.read_bytes()).hexdigest()==proof["ciphertext_sha256"]
    with TemporaryDirectory() as tmp:
        raw=subprocess.run(gpg(Path(tmp))+["--decrypt",str(sealed)],input=(archive_secret+"\n").encode(),
             stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=60,check=True).stdout
    assert hashlib.sha256(raw).hexdigest()==proof["plaintext_sha256"]
    packet=json.loads(raw)
    assert packet["plan"]==PLAN and set(packet["packets"])==set(proof["packets"])=={c for c,_ in order}
    for case,arm in order:
        payload=packet["packets"][case]
        allow(payload,arm)
        meta=proof["packets"][case]
        assert digest(payload)==meta["payload_sha256"] and meta["recorded_preceding_replies"]==(4 if case.endswith("/10") else 5)
        assert meta["kind"]==("structured_review" if case.endswith("/10") else "fresh_diagnostic")
        assert payload["max_tokens"]==meta["max_tokens"]==(16384 if case.endswith("/10") else 4096)
    return plan,order,packet["packets"],proof

def run_fixed(ledger,order,packets,send,on_response):
    ledger.claim()
    results=[]
    for case,arm in order:
        i=ledger.begin((case,arm))
        try:
            response=ledger.account(i,packets[case],send,retry_count="0")
            on_response(case,response)
            ledger.final(i,"complete")
            results.append((case,response))
        except Exception:
            if ledger.summary()["arms"][-1]["state"]=="active":
                ledger.final(i,"execution_transport_failure")
            break
    return results,ledger.summary()

def classify_response(case,response):
    from native_baseline import native_module
    from semantic_sidecar_parser import SemanticSidecarParser
    choices=response.get("choices") or []
    if len(choices)!=1 or not isinstance(choices[0],dict):
        return dict(classification="invalid_choice")
    row=choices[0]
    raw=row.get("message",{}).get("content")
    if row.get("finish_reason")!="stop" or not isinstance(raw,str):
        return dict(classification="unfinished_or_empty",finish_length=row.get("finish_reason")=="length")
    if case.endswith("/10"):
        try:
            value=json.loads(raw)
            return dict(classification="structured_response" if isinstance(value,dict) else "not_json_object")
        except ValueError:
            return dict(classification="invalid_json")
    p=SemanticSidecarParser(native_module(ROOT).OutputParser()).parse(raw)
    if not isinstance(p,dict):
        return dict(classification="not_parsed")
    name=p.get("action_name")
    if name=="Submit":
        source=p.get("action_input")
        rows=source.get("top_3_predictions") if isinstance(source,dict) else None
        return dict(classification="submit_proposed_not_executed",ranked_draft=isinstance(rows,list) and bool(rows))
    return dict(classification="non_submit_not_executed")

def self_test(order,packets):
    # Exercise single-attempt paths without constructing a network client.
    for fail in (False,True):
        attempts, archived = [], []
        class Fixture:
            def __init__(self): self.arms=[]
            def claim(self): assert not self.arms
            def begin(self,pair):
                self.arms.append(dict(state="active"))
                return len(self.arms)-1
            def account(self,index,payload,send,*,retry_count):
                assert retry_count=="0" and index==len(attempts)
                attempts.append(index)
                return send(payload)
            def final(self,index,status): self.arms[index]["state"]=status
            def summary(self): return dict(arms=self.arms)
        def send(payload):
            if fail: raise Denied("Synthetic uncertain delivery")
            return dict(id=str(len(attempts)))
        got,_=run_fixed(Fixture(),order,packets,send,lambda case,response:archived.append((case,response)))
        assert (len(attempts),len(got),len(archived))==((1,0,0) if fail else (2,2,2))

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("verify","live"))
    parser.add_argument("--folder",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    secret=require_key("RCA_TRACE_ARCHIVE_PASSPHRASE")
    plan,order,packets,proof=packet_set(args.folder,secret)
    if args.mode=="verify":
        assert not os.environ.get("CDEA_PROVIDER_SECRET")
        self_test(order,packets)
        print("ASRS_FIXED_PACKET_CHECK "+json.dumps(dict(plan=PLAN,packet_hashes_verified=True,requests=2,provider_calls=0)),flush=True)
        return
    anchor=ensure_event()
    git=require_key("CDEA_LEDGER_TOKEN")
    api=require_key("CDEA_PROVIDER_SECRET")
    assert len({git,api,secret})==3
    args.out.mkdir(mode=0o700,exist_ok=False)
    responses={}
    provider_status=[]
    with session(git,timeout=15) as github, session(api,timeout=300) as provider:
        store=SharedStore(GitHubCAS(github),PRIOR)
        store.ready()
        ledger=NightLedger(store,plan,limit=CAP,run=anchor["run_id"],attempt=1)
        def receive(payload):
            r=provider.post(ENDPOINT,json=payload)
            if r.status_code!=200:
                provider_status.append(r.status_code)
                raise Denied("Provider returned non-200")
            body=r.json()
            if not isinstance(body,dict):
                raise Denied("Unexpected upstream reply")
            return body
        def receive_record(case,response):
            responses[case]=response
            # Save after each verified settlement, not only after both arms.
            with TemporaryDirectory() as crypto:
                temp=Path(crypto)
                raw=temp/"responses.json"
                raw.write_text(json.dumps(responses,sort_keys=True))
                sealed=temp/"responses.gpg"
                subprocess.run(gpg(temp)+["--symmetric","--cipher-algo","AES256","--output",str(sealed),str(raw)],
                    input=(secret+"\n").encode(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=60,check=True)
                target=args.out/"responses.new"
                target.write_bytes(sealed.read_bytes())
                target.replace(args.out/"responses.gpg")
        results,budget=run_fixed(ledger,order,packets,receive,receive_record)
    observed=[dict(case=case,**classify_response(case,r),known_token_usage=r["usage"]["total_tokens"]) for case,r in results]
    summary=dict(plan=PLAN,outcomes=observed,known_usage=sum(r["known_token_usage"] for r in observed),
        conservative_cumulative=budget["night_total"],prior=budget["night_prior"],
        provider_unconfirmed_reservations=budget["requests_reserved"]-budget["requests_settled"],
        provider_error_statuses=provider_status,returned_actions_executed=0,official_submissions=0,automatic_retries=0)
    (args.out/"summary.json").write_text(json.dumps(summary,sort_keys=True)+"\n")
    print("ASRS_FIXED_FOLLOWUPS "+json.dumps(summary,sort_keys=True),flush=True)
    if len(results)!=2:
        raise SystemExit(2)

if __name__=="__main__":
    os.umask(0o077)
    try:main()
    except Exception as e:
        from continuous_cas_wire import reason
        raise SystemExit("ASRS fixed follow-ups failed closed: "+reason(e,Denied))
