"""Short native prefix on every Service, independently of outcome/transport.

A fixture action stream is not how a sampled agent will necessarily behave.
Separate input availability, delivery, adoption and scoring.
"""
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openai.types.chat import ChatCompletion
from asrs_workload import PROTOCOL
from cdea_route_continuation import TRIGGER
from native_baseline import execute as baseline
from overnight_prefix_probe import (ROOT, SETTINGS, fixture, install_denials,
                                    raw_cache, read, reply_fixture, run)

CASES=("boutique/service/25","boutique/service/53")


def fixtures(case):
    cache=raw_cache(ROOT/"benchmark"/case/"tool_cache.json")
    inventory=dict(resource_type="services",name="",namespace="boutique")
    table,=[v for k,v in cache.items() if k.startswith("GetResources:")
            and json.loads(k.partition(":")[2])==inventory]
    names=sorted({line.split()[0] for line in table.strip().splitlines()[1:] if line.strip()})
    for i,name in enumerate(names):
        yield i,[fixture("GetResources",inventory),
                 fixture("GetResources",dict(resource_type="pods",name="",namespace="boutique",output_wide=True)),
                 fixture("DescribeResource",dict(inventory,name=name))]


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
    assert not result["asrs"] and not result["cdea"] and result["tools"]==3 and len(count)==4
    return read(out/"trace.json")["steps"]


def signature(steps):
    assert len(steps)==4 and steps[-1]["action_type"]=="submit"
    assert all(s["action_type"]=="tool" and not s.get("error") and s["observation"] for s in steps[:3])
    rows=[[s[k] for k in ("action_name","action_input","observation")] for s in steps[:3]]
    return sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()


def compare(tmp,case,sealed):
    counts=Counter()
    for idx,script in fixtures(case):
        with patch("cdea_route_continuation.finish",return_value=None):
            old,oldsteps,prior,_,_=run(tmp/("prior"+str(idx)),case,script)
        prompts,steps,entries,state,advice=run(tmp/("actual"+str(idx)),case,script)
        assert sealed[idx]==signature(steps)==signature(oldsteps)
        assert old[:3]==prompts[:3] and entries[:len(prior)]==prior
        counts["same_native_prefix"]+=1
        assert not any('"verified_local_route_comparison":' in p for p in old)
        autonew=entries[len(prior):]
        if not autonew:
            assert old==prompts
            counts["identical_four_requests"]+=1
            continue
        counts["changed_next_request"]+=1
        selected=[a for a in advice if a.get("trigger")==TRIGGER]
        assert len(autonew)==len(selected)==2
        assert [e["args"]["resource_type"] for e in autonew]==["pods","replicasets"]
        for a,e in zip(selected,autonew,strict=True):
            assert a["read"]["receipt"]==e and e["step"]<0 and e["status"]=="observed"
            assert e["step"] in state["semantic_shadow"]["frames"][-1]["visible_refs"]
            assert a["prerequisite_receipt"] in a["selected_basis"]["basis_refs"]
        assert '"verified_local_route_comparison":' in prompts[-1]
        assert '"verified_local_route_comparison":' in state["frames"][-1]["projection"]
        conditions=[v for h,v in state["state"]["V"].items()
                    if h.startswith(PROTOCOL+"@") and all(v[k]=="supported" for k in "BML")]
        assert len(conditions)==1 and conditions[0]["X"]!="supported"
        changes=[{c["condition"] for c in a["effect"]["attributed"]} for a in state["state"]["A"]]
        assert not any(set("ML") & x for x in changes[:-1]) and set("ML")<=changes[-1]
        counts["verified_local_comparison_on_request_four"]+=1
    assert len(sealed)==counts["same_native_prefix"]>0
    print("ROUTE_PREFIX "+json.dumps(dict(case=case,counts=dict(counts),labels_read=0,
          provider_calls=0,asrs=False,model_adoption="not_tested",score="not_computed")),flush=True)
    assert counts["changed_next_request"]==(1 if case.endswith("/25") else 0)


def main(stage,file):
    install_denials(ROOT)
    if stage=="original":
        rows={}
        for case in CASES:
            with TemporaryDirectory() as path:
                rows[case]=[signature(native(Path(path)/str(i),case,s)) for i,s in fixtures(case)]
        file.write_text(json.dumps(rows))
    elif stage=="treatment":
        rows=read(file)
        for case in CASES:
            with TemporaryDirectory() as path:
                compare(Path(path),case,rows[case])
    else:
        raise ValueError("Unrecognized offline stage")


if __name__=="__main__":
    try:
        main(sys.argv[1],Path(sys.argv[2]))
    except Exception as exc:
        import traceback
        where=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit("ROUTE_PREFIX_ERROR "+type(exc).__name__+" "+str(where))
