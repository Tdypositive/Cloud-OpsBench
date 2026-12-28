"""Execute one exact candidate-blind Qwen comparison without tool execution or a native submission."""
import argparse
from copy import deepcopy
from hashlib import sha1,sha256
import inspect,json,os,re,subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import route_cdea_live_guard as guard
import night_journal as journal
from continuous_cas_wire import DurableCAS,reason
from continuous_closed_prefix import prior_closed
from route_cdea_authorized_live import session,require_key,ENDPOINT
from asrs_selective import code_prompt,code_response
from code_semantic_review import prepare_packet

REPO="Tdypositive/Cloud-OpsBench"
BRANCH="research/rca-evidence-validation-2026-12-14"
WORKFLOW=".github/workflows/rca-continuous-asrs-wrong-draft-release.yml"
BASE="128d91c3ea7b1ac9aef7b6bade887a8c97af62d8"
PATH=".github/rca-pilot-ledger/continuous-20261214-1953.json"
OLD_BLOB="0c6bdc69f94f729cc4be24cea7fed909e96c7549"
SOURCE="655d4e38ed7128c6338e4af15aba65ccc070d15a54e84ff51d5b4a230aee784b"
CASE="boutique/codedefect/21"
ARM="native_cdea_asrs"
EXPECTED={"ciphertext_sha256":"872d6011982f974b411ab5a411a6e916702cf540349f9c594a69941f186a3f90","new_artifact_has_no_label":True,"no_automatic_retries":True,"packet_id":"94bf3eaa7a89731eef0accbf250fb7d2835f951ae1a20cf9e3c90710364fc6ca","plaintext_sha256":"f439c044893577f5b89228747fef30855d408cf1583fb223b9d2aba1536bb216","prior_journals_checked":10,"projected_requests":1,"prompt_sha256":"c4e4d60b73ee66cecad640cc666b27f56b83c9ae57840b0bf1fa9799f281c936","provider_calls":0,"source_plan":"655d4e38ed7128c6338e4af15aba65ccc070d15a54e84ff51d5b4a230aee784b","source_run":49322628423,"source_tools_executed":0,"wire_sha256":"0e89775244a97347cb9310a52f27b406b71cbafe4e72295c75061846744ab81c"}
USED=2517708
def read(p):
    return json.loads(p.read_bytes())
def encode(d):
    return json.dumps(d,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
def emit(d):
    print("ASRS_EXACT_COMPARISON "+json.dumps(d,sort_keys=True),flush=True)
def gpg(temp):
    return ["gpg","--homedir",str(temp),"--batch","--no-tty","--pinentry-mode","loopback","--passphrase-fd","0"]
def verify_artifact(folder,key):
    assert read(folder/"proof.json")==EXPECTED
    encrypted=folder/"one-comparison.gpg"
    assert not encrypted.is_symlink() and sha256(encrypted.read_bytes()).hexdigest()==EXPECTED["ciphertext_sha256"]
    with TemporaryDirectory() as tmp:
        raw=subprocess.run(gpg(tmp)+["--decrypt",str(encrypted.resolve())],input=(key+"\n").encode(),
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,timeout=40).stdout
    assert sha256(raw).hexdigest()==EXPECTED["plaintext_sha256"] and len(raw)<1000000
    frozen=json.loads(raw)
    assert set(frozen)=={"case","source_plan","packet","old_draft","provider_payload"}
    assert frozen["case"]==CASE and frozen["source_plan"]==SOURCE
    packet=frozen["packet"]
    assert packet["schema"]=="code_comparison_v2" and packet["packet_id"]==EXPECTED["packet_id"]
    assert guard.digest({k:v for k,v in packet.items() if k!="packet_id"})==packet["packet_id"]
    prompt=code_prompt(packet)
    assert sha256(prompt.encode()).hexdigest()==EXPECTED["prompt_sha256"]
    payload=dict(model="qwen3.8-flash",temperature=0.6,max_tokens=16384,enable_thinking=False,
                 response_format={"type":"json_object"},messages=[{"role":"user","content":prompt}])
    assert frozen["provider_payload"]==payload and guard.digest(payload)==EXPECTED["wire_sha256"]
    return frozen,payload
def configure(root):
    raw=(root/PATH).read_bytes()
    assert sha1(b"blob "+str(len(raw)).encode()+b"\x00"+raw).hexdigest()==OLD_BLOB
    doc=json.loads(raw)
    assert len(doc["batches"])==11 and len([r for b in doc["batches"] for r in b["rows"]])==209
    assert sum(journal.amount(b) for b in doc["batches"])==USED and all(r["settled"] is True for b in doc["batches"] for r in b["rows"])
    assert doc["batches"][-1]["identity"]["run"]=="49322628423"
    prior=guard.digest(doc["batches"])
    plan=dict(sha=BASE,prefix=prior,old_run=49322628423,packet_id=EXPECTED["packet_id"],
              exact_wire=EXPECTED["wire_sha256"],case=CASE,arm=ARM,requests=1,retries=0)
    pid=guard.digest(plan)
    plan["plan_id"]=pid
    def freeze(x):
        if x!=plan or guard.digest({k:v for k,v in x.items() if k!="plan_id"})!=pid:
            raise guard.Denied("Frozen assignment mismatch")
        return ((CASE,ARM),)
    def allow(p):
        if not isinstance(p,dict) or guard.digest(p)!=EXPECTED["wire_sha256"]:
            raise guard.Denied("Request differs from frozen diagnostic route")
    guard.PLAN,journal.PLAN=pid,pid
    guard.freeze_identity,guard.allow=freeze,allow
    journal.PATH,journal.EXPIRES,journal.END,journal.START=PATH,"owner_stop_or_cumulative_cap",float("inf"),1797249187
    old='len(arms) != who["expected_arms"] or any(a["state"] != "complete" for a in arms))):'
    new='(len(arms) != who["expected_arms"] or any(a["state"] != "complete" for a in arms)) and not prior_closed(batch,batches[:i+1],plan))):'
    audit=inspect.getsource(journal.audit)
    assert audit.count(old)==1
    journal.prior_closed=prior_closed
    exec(compile(audit.replace(old,new),"<pinned-continued-audit>","exec"),journal.__dict__)
    prior_rows,current=journal.audit(doc,prior,plan=pid)
    assert current is None and len(prior_rows)==11
    return doc,prior,plan
def run_once(ledger,payload,send):
    ledger.claim()
    i=ledger.begin((CASE,ARM))
    reply=ledger.account(i,payload,send,retry_count="0")
    ledger.final(i,"complete")
    return reply,ledger.summary()
def offline(doc,prior,plan,payload):
    class Store(guard.FixtureCAS):
        url="fixture/contents/"+PATH
    def make():
        s=Store()
        assert s.read()==(0,None)
        s.save(0,doc)
        j=journal.SharedStore(s,prior)
        j.ready()
        return s,journal.NightLedger(j,plan,limit=journal.CAP,run="999991",attempt=1)
    def deny(fn):
        try:
            fn()
        except guard.Denied:
            return
        raise AssertionError("Expected denial")
    s,l=make()
    calls=[]
    valid=dict(model="qwen3.8-flash",usage=dict(prompt_tokens=11,completion_tokens=13,total_tokens=24,
                                           completion_tokens_details=dict(reasoning_tokens=0)))
    def fixture(p):
        rows=s.read()[1]["batches"][-1]["rows"]
        assert rows==[dict(arm=0,charge=guard.RESERVE,settled=False)]
        calls.append(p)
        return valid
    _,x=run_once(l,payload,fixture)
    assert len(calls)==1 and x["night_total"]==USED+24 and x["requests_settled"]==1
    assert s.read()[1]["batches"][:-1]==doc["batches"]
    deny(lambda:run_once(l,payload,fixture))
    assert len(calls)==1
    s,l=make()
    l.claim()
    i=l.begin((CASE,ARM))
    deny(lambda:l.account(i,{**payload,"max_tokens":4096},fixture,retry_count="0"))
    assert s.read()[1]["batches"][-1]["rows"]==[]
    def ambiguous(p):
        fixture(p)
        raise guard.Denied("Provider returned non-200")
    deny(lambda:l.account(i,payload,ambiguous,retry_count="0"))
    deny(lambda:l.account(i,payload,fixture,retry_count="0"))
    assert l.summary()["requests_reserved"]==1 and l.summary()["requests_settled"]==0 and len(calls)==2
    next_bad=deepcopy(doc)
    next_bad["batches"][-1]["rows"][-1]["settled"]=False
    deny(lambda:journal.audit(next_bad,prior,plan=plan["plan_id"]))
    emit(dict(mode="offline",plan=plan["plan_id"],reserve=guard.RESERVE,prior=prior,
              previous_conservative=USED,proof_passed=True,provider_calls=0,
              duplicate_request_denied=True,uncertain_charge_retained=True,modified_wire_denied=True))
def run_identity():
    event=read(Path(os.environ["GITHUB_EVENT_PATH"]))
    ref="refs/heads/"+BRANCH
    sha=os.environ["GITHUB_SHA"]
    run=os.environ["GITHUB_RUN_ID"]
    assert os.environ["GITHUB_REPOSITORY"]==REPO and os.environ["GITHUB_REF"]==ref
    assert os.environ["GITHUB_EVENT_NAME"]=="push" and os.environ["GITHUB_RUN_ATTEMPT"]=="1"
    assert os.environ["GITHUB_WORKFLOW_REF"]==REPO+"/"+WORKFLOW+"@"+ref
    assert re.fullmatch(r"[0-9]+",run) and re.fullmatch(r"[0-9a-f]{40}",sha)
    assert event.get("before")==BASE and event.get("after")==sha and event.get("ref")==ref
    assert event.get("forced") is False and event.get("deleted") is False
    return run
def archive(out,key,response):
    with TemporaryDirectory() as tmp:
        raw=Path(tmp)/"response.json"
        raw.write_bytes(encode(response))
        sealed=out/"comparison-response.gpg"
        subprocess.run(gpg(tmp)+["--symmetric","--cipher-algo","AES256","--output",str(sealed),str(raw)],
            input=(key+"\n").encode(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=45)
        return sha256(sealed.read_bytes()).hexdigest()
def outcome(frozen,response):
    choices=response.get("choices")
    validated=None
    if isinstance(choices,list) and len(choices)==1 and isinstance(choices[0],dict):
        choice=choices[0]
        if choice.get("finish_reason")=="stop":
            try:
                validated=code_response(frozen["packet"],json.loads(choice["message"]["content"]))
            except (ValueError,TypeError,KeyError):
                pass
    old=frozen["old_draft"]["top_3_predictions"][0]["root_cause"]
    selected=(validated or {}).get("selected_cause")
    verdict=(validated or {}).get("comparative_verdict")
    return dict(valid=validated is not None,verdict=verdict,
        old_draft_selected=selected==old,distinct_specific_mechanism=bool(selected and selected!=old),
        selected_cause=selected,independent_causal_proof=False,native_acceptance=False)
def live(args,secret,frozen,payload,prior,plan):
    run=run_identity()
    git=require_key("CDEA_LEDGER_TOKEN")
    api=require_key("CDEA_PROVIDER_SECRET")
    assert len({secret,git,api})==3
    args.out.mkdir(mode=0o700,exist_ok=False)
    with session(git,timeout=15) as gh,session(api,timeout=300) as qwen:
        url=f"https://api.github.com/repos/{REPO}/contents/{PATH}"
        shared=journal.SharedStore(DurableCAS(gh,url,BRANCH,guard.Denied),prior)
        shared.ready()
        ledger=journal.NightLedger(shared,plan,limit=journal.CAP,run=run,attempt=1)
        attempted=0
        def send(p):
            nonlocal attempted
            assert attempted==0
            attempted+=1
            res=qwen.post(ENDPOINT,json=p)
            if res.status_code!=200:
                emit(dict(mode="live",provider_http_status=res.status_code,billing_unknown=True))
                raise guard.Denied("Provider returned non-200")
            data=res.json()
            assert isinstance(data,dict)
            return data
        response,budget=run_once(ledger,payload,send)
        assert attempted==budget["requests_reserved"]==budget["requests_settled"]==1
    encrypted=archive(args.out,secret,response)
    summary=dict(mode="live",plan=plan["plan_id"],packet_id=frozen["packet"]["packet_id"],archive_sha256=encrypted,
                 usage=response["usage"]["total_tokens"],conservative=budget["night_total"],provider_requests=1,
                 tools_executed=0,automatic_retries=0,official_submissions=0,comparison=outcome(frozen,response))
    (args.out/"summary.json").write_bytes(encode(summary))
    emit(summary)
def main():
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=("verify","live"))
    p.add_argument("--pinned",type=Path,required=True)
    p.add_argument("--folder",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    os.umask(0o077)
    secret=require_key("RCA_TRACE_ARCHIVE_PASSPHRASE")
    f,payload=verify_artifact(args.folder,secret)
    doc,prior,plan=configure(args.pinned)
    if args.mode=="verify":
        assert not os.environ.get("CDEA_PROVIDER_SECRET") and not os.environ.get("CDEA_LEDGER_TOKEN")
        offline(doc,prior,plan,payload)
    else:
        live(args,secret,f,payload,prior,plan)
if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit("ASRS exact review failed closed: "+reason(exc,guard.Denied))
