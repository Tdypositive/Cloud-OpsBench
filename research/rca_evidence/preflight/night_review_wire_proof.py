"""Zero-provider regression for the exact recorded numbered review body shape."""
from pathlib import Path
import os
import sys

import night_asrs_review_wire as compat
import route_cdea_live_guard as base


def rejected(fn, kind):
    try:
        fn()
    except kind:
        return
    raise AssertionError("Expected denial before reservation")


def main():
    assert Path(base.__file__).resolve().parent==Path(os.environ["RUNNER_TEMP"],"joint-staged").resolve()
    r=dict(model="qwen3.8-flash",temperature=0.0,max_completion_tokens=16384,
           response_format={"type":"json_object"},messages=[{"role":"user","content":"fixture-no-provider"}])
    original=r.copy()
    rejected(lambda:base.allow(r,"native_cdea_asrs"),base.Denied)
    accepted=compat.normalize(r,"native_cdea_asrs")
    assert r==original and accepted=={k:v for k,v in r.items() if k!="max_completion_tokens"} | {"max_tokens":16384}
    base.allow(accepted,"native_cdea_asrs")
    for bad in [r | {"max_tokens":16384},r | {"max_completion_tokens":4096},
                r | {"max_completion_tokens":True},r | {"response_format":None}]:
        rejected(lambda:compat.normalize(bad,"native_cdea_asrs"),ValueError)
    rejected(lambda:compat.normalize(r,"native_cdea"),ValueError)
    code=compat.adapt_staged_guard(Path(base.__file__).read_text())
    ns={"__name__":"future_guard_fixture"}
    exec(compile(code,"<future_guard_fixture>","exec"),ns)
    ns["freeze_identity"]=lambda _: (("a","native_cdea"),("b","native_cdea_asrs"))
    l=ns["Ledger"](ns["FixtureCAS"](),{},limit=30_000_000,run="fixture",attempt=1)
    h=ns["Denied"]
    sent=[]
    def fake_send(payload):
        sent.append(payload)
        return dict(model="qwen3.8-flash",usage=dict(prompt_tokens=10,completion_tokens=9,total_tokens=19,
                   completion_tokens_details=dict(reasoning_tokens=2)))
    l.claim()
    i=l.begin(l.order[0])
    rejected(lambda:l.account(i,r,fake_send,retry_count="0"),h)
    assert not sent and l.summary()["requests_reserved"]==0
    main=dict(model="qwen3.8-flash",temperature=0.0,max_tokens=4096,messages=r["messages"])
    l.account(i,main,fake_send,retry_count="0")
    l.final(i,"complete")
    i=l.begin(l.order[1])
    l.account(i,r,fake_send,retry_count="0")
    rejected(lambda:l.account(i,accepted,fake_send,retry_count="0"),h)
    l.final(i,"complete")
    assert sent==[main,accepted] and l.summary()["requests_settled"]==2
    print("REVIEW_WIRE_COMPAT {\"original_reject_reproduced\":true,\"same_messages_canonicalized\":true,\"combined_only\":true,\"unchanged_duplicate_denied\":true,\"provider_calls\":0}")


if __name__=="__main__":
    main()
