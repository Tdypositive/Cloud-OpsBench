"""Inspect exactly the same staged native observations in two arms, without labels."""
from contextlib import redirect_stdout
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openai.types.chat import ChatCompletion
from asrs_snapshot import event_age_interval
from asrs_workload import top_field
from cdea_creation_contrast import KEY, TRIGGER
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
    with patch("cdea_creation_contrast.finish",return_value=None), patch("cdea_creation_contrast.project",return_value=None):
        prev, native_before, prev_entries, prev_state, _=run(tmp/("prior"+str(i)),case,script)
    prompts, steps, entries, state, advice=run(tmp/("treat"+str(i)),case,script)
    assert sig(steps,i)==expected==sig(native_before,i)
    assert prev[:2]==prompts[:2]
    pulse=dict(case=case,identical_native_actions=i,source_local_older_account_events=old,
                provider_calls=0,label_reads=0,score="not_computed",adoption="not_tested")
    if not old:
        assert prev==prompts and entries==prev_entries and prev_state==state
        assert not any(a.get("trigger")==TRIGGER for a in advice)
        assert not any(KEY in prompt for prompt in prompts)
        pulse.update(changed=False,scope_control="no_old_account_on_this_active_replicaset",
                     additional_automatic_reads=0,global_exclusion=False)
    else:
        selected=[row for row in advice if row.get("trigger")==TRIGGER]
        assert len(selected)==3
        assert [a["next_context"] for a in selected]==[
            "account_identity","current_quota_inventory","current_named_quota"]
        assert all(a["status"]=="read" for a in selected)
        earlier=prev_entries[:3]
        assert all(a==b for a,b in zip(earlier,entries[:3],strict=True))
        assert all(m not in prev[2] for m in (KEY,TRIGGER))
        projection=state["frames"][2]["projection"]
        from cdea_online_state import MARKER
        report=json.loads(projection.split(MARKER,1)[1].splitlines()[0])[KEY]
        assert report["refs"]==[-4,-3,-2,-1,2]
        assert report["account_observed_at_capture"] and report["current_displayed_quota_matches_rejection"]
        assert report["older_last_displayed_age_seconds"][0][0]>report["newer_last_displayed_age_seconds"][0][1]
        assert report["limits"] and KEY in prompts[2]
        assert prev_state["frames"][2]["prefix"]==3 and state["frames"][2]["prefix"]==6
        for row in selected:
            e=row["read"]["receipt"]
            refs=row["selected_basis"]["basis_refs"]
            assert e["step"]<0 and e["status"]=="observed" and e["step"] not in refs
            assert set(row["creation_basis_refs"])<=set(refs) and row["prerequisite_receipt"] in refs
            assert e["step"] in state["semantic_shadow"]["frames"][2]["visible_refs"]
        newer=state["state"]["V"][report["newer_observed_rejection"]]
        older=state["state"]["V"][report["older_observed_mechanism"]]
        assert newer["X"]=="unknown" and older["L"]=="unknown"
        pulse.update(changed=True,additional_automatic_reads=len(selected),condition_report_round=3,
                     source_refs=report["refs"],account_capture_positive=True,
                     captured_same_quota_match=True,global_exclusion=False)
    print("CREATION_CONTRAST "+json.dumps(pulse),flush=True)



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
