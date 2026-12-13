"""Offline shape checks on the actual scoped Loopback Ledger."""
from route_cdea_live_guard import Denied, FixtureCAS, Ledger, allow, freeze_identity, gateway
from urllib.request import Request, ProxyHandler, build_opener
import json


def reject(call):
    try:
        call()
    except Denied:
        return
    raise AssertionError("expected denied review dispatch")


def payload(n,text):
    return dict(model="qwen3.8-flash",temperature=0.0,max_tokens=n,messages=[dict(role="user",content=text)])


def prove(plan):
    reject(lambda:allow(payload(16384,"review without capability")))
    l=Ledger(FixtureCAS(),plan,limit=30_000_000,run="001",attempt=1)
    l.claim()
    calls=[]
    def fixture(p):
        calls.append(p["max_tokens"])
        return dict(model="qwen3.8-flash",usage=dict(prompt_tokens=10,completion_tokens=9,total_tokens=19,
                     completion_tokens_details=dict(reasoning_tokens=2)))
    for pair in freeze_identity(plan):
        i=l.begin(pair)
        main,review=payload(4096,"native diagnostic"),payload(16384,"same review body")
        reject(lambda:l.account(i,main,fixture,retry_count="1"))
        reject(lambda:l.account(i,payload(32768,"overlooked ceiling"),fixture,retry_count="0"))
        l.account(i,main,fixture,retry_count="0")
        if pair[1]=="native_cdea_asrs":
            with gateway(l,i,fixture) as (base,key):
                assert base.startswith("http://127.0.0.1:") and base.endswith("/v1")
                req=Request(base+"/chat/completions",data=json.dumps(review).encode(),headers={
                    "Authorization":"Bearer "+key,"Content-Type":"application/json","x-stainless-retry-count":"0"})
                with build_opener(ProxyHandler({})).open(req,timeout=5) as response:
                    assert json.loads(response.read())["usage"]["total_tokens"]==19
            reject(lambda:l.account(i,review,fixture,retry_count="0"))
        else:
            reject(lambda:l.account(i,review,fixture,retry_count="0"))
        l.final(i,"complete")
    assert calls.count(4096)==4 and calls.count(16384)==2
    assert l.summary()["requests_settled"]==6 and l.summary()["conservative_tokens"]==126
    return dict(shared_diagnostic_output_ceiling=4096,combined_review_output_ceiling=16384,
                non_asrs_review_rejected=True,unchanged_review_repeat_denied_before_reserve=True,
                fixture_review_loopback_dispatches=2,fixture_only_provider_calls=0)
