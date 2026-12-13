"""Offline test fixture for payment gate. Never calls the model provider."""
import base64
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import httpx
from openai import OpenAI

from guard import BRANCH, Denied, GATE_PATH, Ledger, LIMIT, MODEL, RESERVE, PLAN, gateway, make_client

class Resp:
    def __init__(self,status,data=None):
        self.status_code,self.data=status,data
    def json(self):
        return self.data

class Memory:
    def __init__(self):
        self.version=0
        self.blob=None
    def get(self,*args,**kwargs):
        return Resp(404) if self.blob is None else Resp(200, deepcopy(self.blob))
    def put(self,*args,json):
        previous=json.get("sha")
        if previous != (self.blob or {}).get("sha"):
            return Resp(409)
        self.version+=1
        self.blob=dict(sha=str(self.version), content=json["content"], encoding="base64")
        return Resp(201 if previous is None else 200)

def denied(f):
    try:
        f()
    except Denied:
        return
    raise AssertionError("Expected fail-closed denial")

def usage(prompt):
    return dict(prompt_tokens=prompt, completion_tokens=10,total_tokens=prompt+10,
        completion_tokens_details={"reasoning_tokens":3})

def reply(tokens, text="Thought: check.\nAction: GetAlerts\nAction Input: {}"):
    data=dict(id="mock-id", object="chat.completion",model=MODEL,created=1,
        choices=[dict(index=0,finish_reason="stop",message=dict(role="assistant",content=text))],
        usage=usage(tokens))
    return json.dumps(data).encode(), data

def payload():
    return dict(model=MODEL, messages=[{"role":"user","content":"synthetic"}],temperature=0.0,max_tokens=4096)

def main():
    memory=Memory()
    a=Ledger(memory,"test")
    a.claim()
    denied(a.claim)
    first,state=a.read()
    a.write(state,first)
    denied(lambda:a.write(state,first))

    calls=[]
    def bill(p):
        calls.append(p)
        assert a.summary()["conservative_tokens"] == RESERVE
        return reply(LIMIT-RESERVE-12)
    with gateway(a,bill) as (url,key), make_client(key) as client:
        with OpenAI(base_url=url,api_key=key,max_retries=0,http_client=client) as sdk:
            assert sdk.chat.completions.create(**payload()).usage.total_tokens == LIMIT-RESERVE-2
        for _ in range(2):
            with make_client(key) as raw:
                r=raw.post(url+"/chat/completions",json=payload())
                assert r.status_code==429
    assert len(calls)==1
    ledger=a.summary()
    assert ledger["settled"]==1 and ledger["conservative_tokens"]==LIMIT-RESERVE+1

    b=Ledger(Memory(),"test")
    b.claim()
    refused=payload()
    refused["n"]=2
    denied(lambda:b.account(refused,lambda _:None))
    assert b.summary()["requests_reserved"]==0
    # A delivered result with missing usage cannot release any budget.
    denied(lambda:b.account(payload(),lambda _: (b"response",{"usage":{}})))
    assert b.summary()["conservative_tokens"]==RESERVE and b.summary()["settled"]==0
    denied(lambda:b.account(payload(),lambda _: (_ for _ in ()).throw(AssertionError("unexpected provider call"))))
    denied(b.claim)

    # Actual frozen native entrypoint must send its diagnostic request through
    # the guard with the documented model/temperature/token settings.
    c=Ledger(Memory(),"native-smoke")
    c.claim()
    inputs=[]
    def fake(p):
        inputs.append(p)
        return reply(1000)
    worker=Path(sys.argv[1]).resolve()/"research/rca_evidence/runtime/native_main_experiment.py"
    plan=Path(sys.argv[2]).resolve()
    with TemporaryDirectory() as tmp, gateway(c,fake) as (url,key):
        out=Path(tmp)/"run"
        env={k:v for k,v in os.environ.items() if k in ("PATH","HOME","LANG","LC_ALL","TMPDIR")}
        env.update(RCA_API_BASE=url,RCA_API_KEY=key)
        with (Path(tmp)/"private-console").open("wb") as private:
            subprocess.run([sys.executable,str(worker),"run","--plan",str(plan),
                "--output",str(out),"--authorize-live"],cwd=Path(sys.argv[1]).resolve(),
                env=env,stdout=private,stderr=subprocess.STDOUT,timeout=180,check=True)
        # Do not inspect or publish any private model input.
        assert len(inputs)>=2 and len(inputs)==c.summary()["settled"]
    print(json.dumps(dict(proxy_sdk=True,frozen_native_proxy=True,
        simulated_requests=len(inputs), cap_boundary_rejected=True, incomplete_usage_stays_reserved=True,
        stale_memory_rejected=True, live_provider_calls=0)))

    # Real branch compare-and-swap exercise, on a distinct test path only.
    gh_token=os.environ.pop("CDEA_LEDGER_TOKEN")
    with make_client(gh_token) as client:
        path=GATE_PATH.removesuffix(".json")+"-ci-"+os.environ["GITHUB_RUN_ID"]+".json"
        live=Ledger(client,"offline-test",path)
        live.claim()
        denied(live.claim)
        sha, data = live.read()
        data["entries"]=[dict(id="fake",settled=False,charge=RESERVE)]
        live.write(data,sha)
        denied(lambda:live.write(data,sha))
        assert live.summary()["conservative_tokens"]==RESERVE
        denied(lambda:live.account(payload(),lambda _: (_ for _ in ()).throw(AssertionError("unexpected provider call"))))
        assert client.get(live.url.replace(path,GATE_PATH),params={"ref":BRANCH}).status_code==404
    print(json.dumps(dict(real_github_cas=True, duplicate_start_rejected=True,
        stale_write_rejected=True, live_execution_claim_absent=True, live_provider_calls=0)))

if __name__ == "__main__":
    main()
