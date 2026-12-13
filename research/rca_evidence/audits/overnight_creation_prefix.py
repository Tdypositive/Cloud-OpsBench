"""Inspect exactly the same staged native observations in two arms, without labels."""
from contextlib import redirect_stdout
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from openai.types.chat import ChatCompletion
from asrs_snapshot import event_age_interval
from asrs_workload import top_field
from native_baseline import execute as baseline
from overnight_prefix_probe import (ROOT, SETTINGS, fixture, install_denials,
                                    raw_cache, read, reply_fixture, run)

CASES = ("boutique/admission/12", "boutique/admission/41")


def per_case(case):
    ns = "boutique"
    cache = raw_cache(ROOT/"benchmark"/case/"tool_cache.json")
    rows = [(k.partition(":")[0], json.loads(k.partition(":")[2]), v)
            for k, v in cache.items() if k.startswith(("GetResources:", "DescribeResource:"))]
    related = []
    for tool, args, raw in rows:
        if tool != "DescribeResource" or args.get("namespace") != ns or args.get("resource_type") != "deployments":
            continue
        if not isinstance(raw, str):
            continue
        if (top_field(raw,"Replicas") or "").startswith("1 desired | 0 updated | 0 total | 0 available"):
            active=(top_field(raw,"NewReplicaSet") or "").split(" (0/1 replicas created)")
            if len(active)==2 and active[0] and not active[1]:
                related.append((args["name"], active[0]))
    app, rs = related[0] if len(related)==1 else (None,None)
    assert app and rs, len(related)
    most_recent = []
    for tool,args,raw in rows:
        if tool=="DescribeResource" and args.get("resource_type")=="replicasets" and args.get("name")==rs:
            most_recent += [line for line in raw.splitlines() if event_age_interval(line)]
    events = [line for line in most_recent if "exceeded quota" in line]
    earlier = [line for line in most_recent if 'not found' in line and 'looking up service account' in line]
    assert events
    quad = [
        fixture("GetResources",dict(namespace=ns,resource_type="deployments",name="")),
        fixture("DescribeResource",dict(namespace=ns,resource_type="deployments",name=app)),
        fixture("DescribeResource",dict(namespace=ns,resource_type="replicasets",name=rs)),
        fixture("DescribeResource",dict(namespace=ns,resource_type="serviceaccounts",name=app)),
    ]
    return quad, len(earlier)


def sig(steps,n):
    rows=[[s[k] for k in ("action_name","action_input","observation")] for s in steps[:n]]
    assert len(rows)==n and all(row[2] for row in rows)
    return sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()


def native(out,case,script):
    count=[]
    def fixed(**kwargs):
        record=reply_fixture()
        if len(count)<len(script):
            record["choices"][0]["message"]["content"]=script[len(count)]
        count.append(True)
        return ChatCompletion.model_validate(record)
    with (out.parent/"worker.private").open("a") as private,redirect_stdout(private):
        result=baseline(ROOT,case,out,model="qwen3.8-flash",temperature=0.0,
                        steps=SETTINGS["models"],diagnostic_tokens=SETTINGS["diagnostic_tokens"],
                        qwen=False,endpoint="https://offline.invalid/v1",secret="offline-fixture-never-provider",
                        fixture=fixed,shared_output_protocol=True,provider_timeout_seconds=300)
    assert not result["asrs"] and not result["cdea"] and result["tools"]==len(script)
    assert len(count)==len(script)+1
    return read(out/"trace.json")["steps"]


def evaluate(tmp,case,i,script,old,expected):
    prompts, steps, entries, state, advice=run(tmp/("treat"+str(i)),case,script)
    assert sig(steps,len(script)) == expected
    auto=[(e["step"],e["tool"],e["args"].get("resource_type"),e["status"])
          for e in entries if e["step"]<0]
    attributions=[dict(ref=a["ref"],
                       conditions=sorted({x["condition"] for x in a["effect"]["attributed"]}))
          for a in state["state"]["A"]]
    current=state["state"]["V"]
    print("CREATION_BASELINE "+json.dumps(dict(case=case,identical_native_actions=len(script),
          source_local_older_account_events=old,automatic=auto,attributions=attributions,
          current_conditions={key.partition("@")[0]:val for key,val in current.items()},
          offered=[(a.get("status"),a.get("trigger"),bool(a.get("selected_signature"))) for a in advice],
          provider_calls=0, label_reads=0,
          assessment="actual_hook_offline_prefix_no_adoption_or_score")),flush=True)


def main(stage,file):
    install_denials(ROOT)
    if stage=="original":
        rows={}
        for case in CASES:
            script, previous=per_case(case)
            with TemporaryDirectory() as tmp:
                rows[case]=[sig(native(Path(tmp)/str(i),case,script[:i]),i) for i in (2,3,4)]
        file.write_text(json.dumps(rows))
    elif stage=="treatment":
        rows=read(file)
        for case in CASES:
            script, previous=per_case(case)
            with TemporaryDirectory() as tmp:
                for i, expected in zip((2,3,4),rows[case],strict=True):
                    evaluate(Path(tmp),case,i,script[:i],previous,expected)
    else:
        raise ValueError("unrecognized offline stage")


if __name__=="__main__":
    try:
        main(sys.argv[1],Path(sys.argv[2]))
    except Exception as exc:
        import traceback
        where=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("CREATION_BASELINE_ERROR "+type(exc).__name__+" "+str(where))
