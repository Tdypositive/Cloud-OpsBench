"""Drive the unmodified native harness with saved model outputs, never a live client."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from archive_review_pairs import collect, read, restore
from cdea_event_delivery import verify, MARKER, TRIGGER
from cdea_node_probe import node_history
from diagnostic_isolation_probe import metadata_canary, guarded_completion, verify_isolation
from native_baseline import ROOT
from native_treatment import execute
from cdea_online_state import verify_delivery


def run(case, actions, path, active):
    sent = []
    def respond(**kwargs):
        assert not kwargs.get("response_format")
        i = len(sent)
        sent.append(kwargs["messages"][0]["content"])
        return NS(choices=[NS(message=NS(content=actions[i]),finish_reason="stop")],
                  usage=NS(prompt_tokens=10,completion_tokens=5,
                           model_dump=lambda **kw:dict(prompt_tokens=10,completion_tokens=5)),
                  model="fixture",id=str(i))
    with metadata_canary(ROOT/"benchmark"/case) as audit, redirect_stdout(StringIO()):
        sdk = NS(chat=NS(completions=NS(create=guarded_completion(respond,audit))))
        result = execute(ROOT,case,path,cdea=True,asrs=False,settings=dict(tools=40,models=40,
                         diagnostic_tokens=4096,review_tokens=16384),model="fixture",temperature=0,
                         qwen=False,sdk=sdk,stateful_cdea=True,node_event_lines=active)
    verify_isolation(audit)
    trace,ledger,obs,advice,reviews = [read(path/(name+".json"))
        for name in ("trace","ledger","observations","advice","reviews")]
    assert not reviews and not result["asrs"] and len(sent)==len(actions)
    assert all(s["prompt"]==p for s,p in zip(trace["steps"],sent,strict=True))
    from shared_output_protocol import AUTO_MARKER
    for prompt in sent:
        if AUTO_MARKER in prompt:
            rows=json.loads(prompt.rsplit(AUTO_MARKER,1)[1])
            assert isinstance(rows,list) and rows
            for row in rows:
                original,=[r["observation"] for r in obs if r["step"]==row["ref"]]
                assert row["observation"]==original
    verify_delivery(trace,ledger,result,True)
    verify(trace,ledger,obs,advice,active)
    events = []
    for item in advice:
        if item.get("trigger")!=TRIGGER:
            continue
        receipt = item["read"]["receipt"]
        ref = receipt["step"]
        raw, = [r["observation"] for r in obs if r["step"]==ref]
        source = item["source_step"]
        assert MARKER in sent[source] and MARKER in sent[-1]
        assert json.dumps(raw,ensure_ascii=False) not in sent[source]
        events.append(node_history(raw,receipt["args"]["name"])["status"])
    return sent,events,result["tools"],trace["steps"][-1]["action_type"]


def main():
    from node_event_brief import paired
    from node_event_receipts import audit, delivery
    if not __debug__:
        raise RuntimeError("Offline checks require assertions")
    brief, receipts, delivered = Counter(), Counter(), Counter()
    counts=Counter()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        restore(root,include=lambda p:p.name in {"model.jsonl","trace.json","result.json","plan.json",
                                                   "reviews.json","submission_reviews.json","review.jsonl"})
        rows=collect(root)
        assert len(rows)==61
        for i,rec in enumerate(rows):
            case="boutique/"+"/".join(rec["case"])
            actions=[s["raw_model_output"] for s in read(root/rec["path"])["steps"][:rec["n"]]]
            before,none,t0,old=run(case,actions,root/f"off-{i}",False)
            after,events,t1,new=run(case,actions,root/f"on-{i}",True)
            reference = root / f"on-{i}"
            receipts.update(audit(case, reference))
            delivered.update(delivery(reference, after))
            brief.update(paired(run, case, actions, reference, root / f"brief-{i}", after))
            assert not none and old==new and before[0]==after[0]
            changed=before!=after
            assert changed==bool(events)
            counts.update(events)
            counts.update(traces=1,changed=int(changed),extra_tools=t1-t0,
                          final_request_changed=int(before[-1]!=after[-1]),
                          submit=int(new=="submit"),model_calls=len(after),
                          request_byte_delta=sum(len(p.encode()) for p in after)-sum(len(p.encode()) for p in before))
            if (i+1)%10==0:
                print("WIRE progress",i+1,flush=True)
    assert brief["requests"] == counts["model_calls"]
    assert delivered["first"] + delivered["undelivered"] == receipts["cdea"]
    for label, values in (("BRIEF", brief), ("RECEIPTS", receipts), ("DELIVERY", delivered)):
        print(label, json.dumps(values, sort_keys=True), flush=True)
    print("WIRE complete",json.dumps(counts,sort_keys=True),flush=True)


if __name__=="__main__":
    main()
