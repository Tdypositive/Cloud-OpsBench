"""Three-arm CDEA experiment driver over immutable native revisions.

The existing native plans are compatibility envelopes, not the authorized
matrix. Only contract assignments are dispatched. All scoring uses the
original scorer, after encrypted raw replay archives have been created.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from cdea_independent_v2_design import ARMS, OLD, NEW, freeze, read, write, digest

HERE=Path(__file__).resolve()
CHECKOUTS={"old-plan.json":"previous","new-plan.json":"candidate"}
EXPECTED_MARKER_KEYS={"schema","authorize_paid_cdea_independent","frozen_driver_revision",
                      "contract_id","old_revision","new_revision","planned_runs",
                      "preflight_run_id","encrypted_trace_archive_required"}

def env_without_secrets():
    env=os.environ.copy()
    for k in ("RCA_API_KEY","DASHSCOPE_API_KEY","OPENAI_API_KEY","RCA_TRACE_ARCHIVE_PASSPHRASE"):
        env.pop(k,None)
    return env

def native_script(root):
    return root/"research/rca_evidence/runtime/native_main_experiment.py"

def native_import(root):
    sys.path.insert(0,str(root/"research/rca_evidence/runtime"))
    import native_main_experiment as native
    assert native.ROOT.resolve()==root.resolve()
    return native

def roots(workspace,plan_name):
    return workspace/CHECKOUTS[plan_name]

def validate(workspace,plans):
    contract=read(plans/"contract.json")
    with TemporaryDirectory() as d:
        check=Path(d)/"contract.json"
        freeze(plans/"old-plan.json",plans/"new-plan.json",plans/"cohort.json",check)
        assert check.read_bytes()==(plans/"contract.json").read_bytes()
    assert contract["planned_runs"]==12
    assert contract["all_asrs_disabled"] is True
    assert len({(a["case"],a["arm"]) for a in contract["assignments"]})==12
    for name,revision in (("old-plan.json",OLD),("new-plan.json",NEW)):
        root=roots(workspace,name)
        assert subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip()==revision
        subprocess.run([sys.executable,str(native_script(root)),"preflight","--plan",str(plans/name)],
                       cwd=root,env=env_without_secrets(),check=True)
    return contract

def authorize(contract,marker):
    m=read(marker)
    assert set(m)==EXPECTED_MARKER_KEYS and m["schema"]==1
    assert m["authorize_paid_cdea_independent"] is True
    assert m["encrypted_trace_archive_required"] is True
    assert m["contract_id"]==contract["contract_id"] and m["planned_runs"]==12
    assert m["old_revision"]==OLD and m["new_revision"]==NEW
    assert type(m["preflight_run_id"]) is int and m["preflight_run_id"]>0
    return m

def append_event(out,event):
    with (out/"events.jsonl").open("a",encoding="utf-8") as f:
        f.write(json.dumps(event,sort_keys=True)+"\n")
    print(json.dumps(event,sort_keys=True),flush=True)

def prepare_run_dirs(plans,out,contract):
    out.mkdir(mode=0o700,exist_ok=False)
    write(out/"contract.json",contract)
    for name,folder in CHECKOUTS.items():
        target=out/folder
        target.mkdir(mode=0o700)
        shutil.copyfile(plans/name,target/"plan.json")

def run(workspace,plans,out,marker):
    contract=validate(workspace,plans)
    authorize(contract,marker)
    key=os.environ.get("RCA_API_KEY","")
    assert key.strip()
    prepare_run_dirs(plans,out,contract)
    for row in contract["assignments"]:
        root=roots(workspace,row["plan"])
        run_root=out/CHECKOUTS[row["plan"]]
        path=run_root/row["case"]/row["native_arm"]
        assert not path.exists()
        identity={k:row[k] for k in ("case","arm","revision","native_arm")}
        append_event(out,{"event":"started",**identity})
        env=env_without_secrets()
        env.update(RCA_API_KEY=key,RCA_API_BASE="https://dashscope.aliyuncs.com/compatible-mode/v1",
                   RCA_CAPTURE_MODEL_PROMPTS="1")
        # Each assignment is a fresh original native worker. No retries.
        result=subprocess.run([sys.executable,str(native_script(root)),"worker","--plan",
            str(run_root/"plan.json"),"--case",row["case"],"--arm",row["native_arm"],
            "--output",str(path),"--authorize-live"],cwd=root,env=env,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if result.returncode:
            append_event(out,{"event":"worker_failed",**identity})
            return 1
        # Validate every completed arm using its original runtime, without
        # exposing private model responses or reading any score labels.
        try:
            raw=subprocess.check_output([sys.executable,str(HERE),"check-one",
                "--root",str(root),"--runs",str(run_root),"--case",row["case"],
                "--arm",row["native_arm"]],cwd=root,env=env_without_secrets(),text=True)
            record=json.loads(raw)
        except (subprocess.CalledProcessError,ValueError):
            append_event(out,{"event":"arm_validation_failed",**identity})
            return 1
        append_event(out,{"event":"completed",**identity,"status":record["status"],
                          "model_calls":record["model_calls"],"tools":record["tools"]})
        accounting=record["model_accounting"]
        if (accounting["provider_stop"] is not None or record["status"]=="run_failure"
                or any(k!="received" for k in accounting["status_counts"])):
            append_event(out,{"event":"provider_halt",**identity})
            return 1
    return 0

def selected_rows(contract,folder):
    return [r for r in contract["assignments"] if CHECKOUTS[r["plan"]]==folder]

def native_archive(root,runs,out,fixture=False):
    native=native_import(root)
    from private_trace_archive import collect,pack
    plan=native.verify_plan(root,read(runs/"plan.json"))
    contract=read(runs.parent/"contract.json")
    assigned=selected_rows(contract,runs.name)
    selected={(a["case"],a["native_arm"]) for a in assigned}
    files,manifest=collect(runs)
    missing={(a["case"],a["arm"]) for a in manifest["missing"]}
    complete=selected-missing
    # Other compatibility-envelope arms must have no files at all.
    for item in plan["assignments"]:
        for arm in item["arms"]:
            if (item["case"],arm) not in selected:
                assert not (runs/item["case"]/arm).exists()
    secret=os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE","")
    report=pack(runs,out,secret)
    assert report["complete_arms"]==len(complete)
    # Round-trip check against the same byte manifest, including partial
    # runs. The archive report distinguishes unassigned from missing work.
    import tarfile,io
    with TemporaryDirectory() as tmp:
        raw=subprocess.run(["gpg","--homedir",tmp,"--batch","--no-tty",
            "--pinentry-mode","loopback","--passphrase-fd","0","--decrypt",str(out)],
            input=(secret+"\n").encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            env={"PATH":os.environ.get("PATH","/usr/bin:/bin")},check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(raw),mode="r:gz") as tar:
            recovered={}
            for member in tar:
                assert member.isfile() and member.name not in recovered
                recovered[member.name]=tar.extractfile(member).read()
        assert json.loads(recovered.pop("archive-manifest.json"))==manifest
        assert recovered==files
    return {**report,"selected_planned":len(selected),"selected_complete":len(complete),
            "selected_missing":[list(x) for x in sorted(selected&missing)],
            "unassigned_compatibility_arms":manifest["planned_arms"]-len(selected),
            "byte_exact_roundtrip":True}

def native_evaluate(root,runs,fixture=False):
    native=native_import(root)
    from hard_pilot_analysis import analyze
    from native_independent_evidence import packet,RUBRIC,VERDICTS,CONDITIONS
    score=native.score(root,runs,allow_fixture=fixture)
    analysis=analyze(root,runs,score)
    contract=read(runs.parent/"contract.json")
    selected=selected_rows(contract,runs.name)
    aliases={(a["case"],a["native_arm"]):a["arm"] for a in selected}
    metrics={(r["case"],r["arm"]):r["metrics"] for r in score["per_case_metrics"]}
    full={(r["case"],r["arm"]):r for r in analysis["full_receipt_rows"]}
    rows=[]
    packets=[]
    for r in score["diagnostics"]["runs"]:
        k=(r["case"],r["arm"])
        assert k in aliases
        assert k in metrics and k in full
        path=runs/k[0]/k[1]
        result=read(path/"result.json")
        assert result["asrs"] is False
        roles=Counter()
        if (path/"advice.json").is_file():
            for a in read(path/"advice.json"):
                if a.get("status")=="read":
                    basis=a.get("selected_basis") or {}
                    roles[basis.get("diagnostic_question") or basis.get("role") or "unclassified"]+=1
        rows.append({"case":k[0],"arm":aliases[k],"native_arm":k[1],"metrics":metrics[k],
                     "full_receipt_process":full[k]["supplementary_full_receipt_process"],
                     "status":r["status"],"tools":r["tools"],"model_calls":r["model_calls"],
                     "tokens":r["model_accounting"]["total_tokens"],"automatic_reads":r["automatic_reads"],
                     "acquisition_roles":dict(roles)})
        p=packet(path,k[1],result)
        if p is not None:
            packets.append({"identity":{"case":k[0],"arm":aliases[k],"status":r["status"]},"packet":p})
    return {"rows":rows,"packets":packets,"rubric":RUBRIC,
            "verdicts":sorted(VERDICTS),"conditions":list(CONDITIONS)}

def aggregate(contract,parts,out):
    rows=[r for p in parts for r in p["rows"]]
    planned={(r["case"],r["arm"]) for r in contract["assignments"]}
    index={(r["case"],r["arm"]):r for r in rows}
    assert len(index)==len(rows) and index.keys()<=planned
    cases=sorted({c for c,a in planned})
    common=[c for c in cases if all((c,a) in index for a in ARMS)]
    def avg(values):
        return sum(values)/len(values) if values else None
    metrics=("JRA","CA","FA","ECR","EOC","MC","EE")
    summaries={}
    for arm in ARMS:
        rs=[r for r in rows if r["arm"]==arm]
        summaries[arm]={"planned":len(cases),"completed":len(rs),
            "official_metrics_common_cases":{m:avg([index[c,arm]["metrics"][m] for c in common]) for m in metrics},
            "full_receipt_ECR_common_cases":avg([index[c,arm]["full_receipt_process"]["ECR"] for c in common]),
            "mean_tokens_complete_usage_only":avg([r["tokens"] for r in rs if r["tokens"] is not None]),
            "mean_model_calls":avg([r["model_calls"] for r in rs]),"mean_tools":avg([r["tools"] for r in rs]),
            "statuses":dict(Counter(r["status"] for r in rs))}
    contrasts={}
    for left,right in contract["paired_contrasts"]:
        matched=[c for c in cases if (c,left) in index and (c,right) in index]
        contrasts[left+"->"+right]={"matched":len(matched),
            "right_minus_left":{m:avg([index[c,right]["metrics"][m]-index[c,left]["metrics"][m] for c in matched]) for m in metrics}}
    result={"contract_id":contract["contract_id"],"planned":len(planned),"completed":len(rows),
        "common_scored_cases":len(common),"missing":[list(x) for x in sorted(planned-index.keys())],
        "arms":summaries,"paired_contrasts":contrasts,"per_case_metrics":rows,
        "independent_evidence_ratings_collected":0,"scope":"descriptive_development_only"}
    write(out/"score.json",result)
    # Pool and shuffle independent packets across revisions; keep identity
    # mapping separate. No group name or evaluation label in review packets.
    candidates=[p for part in parts for p in part["packets"]]
    assert all(p["rubric"]==parts[0]["rubric"] and p["verdicts"]==parts[0]["verdicts"]
               and p["conditions"]==parts[0]["conditions"] for p in parts)
    random.Random(contract["seed"]).shuffle(candidates)
    packets=[]
    mapping=[]
    for i,p in enumerate(candidates,1):
        rid=f"R{i:05d}"
        packets.append(dict(p["packet"],review_id=rid))
        mapping.append(dict(p["identity"],review_id=rid))
    blind=out/"blind-review"
    blind.mkdir(mode=0o700)
    write(blind/"review_packets.json",{"rubric":parts[0]["rubric"],"verdicts":parts[0]["verdicts"],"packets":packets})
    write(blind/"review_template.json",{"reviews":[{"review_id":p["review_id"],
        "conditions":{k:{"verdict":None,"references":[],"rationale":""} for k in parts[0]["conditions"]},
        "limitations":""} for p in packets]})
    write(blind/"private_mapping.json",{"contract_id":contract["contract_id"],"mapping":mapping,
        "planned":[{"case":c,"arm":a} for c,a in sorted(planned)]})
    print(json.dumps({"cdea_independent_result":result},sort_keys=True))
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="mode",required=True)
    for mode in ("validate","run","dry-run"):
        a=sub.add_parser(mode)
        a.add_argument("--workspace",type=Path,required=True)
        a.add_argument("--plans",type=Path,required=True)
        if mode=="run":
            a.add_argument("--out",type=Path,required=True)
            a.add_argument("--marker",type=Path,required=True)
    for mode in ("check-one","archive-one","evaluate-one"):
        a=sub.add_parser(mode)
        a.add_argument("--root",type=Path,required=True)
        a.add_argument("--runs",type=Path,required=True)
        if mode=="check-one":
            a.add_argument("--case",required=True)
            a.add_argument("--arm",required=True)
        else:
            a.add_argument("--out",type=Path,required=True)
            a.add_argument("--fixture",action="store_true")
    a=sub.add_parser("aggregate")
    a.add_argument("--runs",type=Path,required=True)
    a.add_argument("--out",type=Path,required=True)
    a.add_argument("--parts",type=Path,nargs=2,required=True)
    a=p.parse_args()
    if a.mode in {"validate","dry-run","run"}:
        ws,plans=a.workspace.resolve(),a.plans.resolve()
        if a.mode=="run":
            sys.exit(run(ws,plans,a.out.resolve(),a.marker.resolve()))
        contract=validate(ws,plans)
        if a.mode=="dry-run":
            print(json.dumps({"dispatch_dry_run":contract["assignments"],"new_model_requests":0},sort_keys=True))
        return
    if a.mode=="aggregate":
        aggregate(read(a.runs/"contract.json"),[read(p) for p in a.parts],a.out)
        return
    root,runs=a.root.resolve(),a.runs.resolve()
    if a.mode=="check-one":
        native=native_import(root)
        plan=native.verify_plan(root,read(runs/"plan.json"))
        assert a.arm in {"native_baseline","native_cdea"}
        r=native.arm_record(runs/a.case/a.arm,a.case,a.arm,plan)
        assert r is not None
        print(json.dumps(r,sort_keys=True))
    elif a.mode=="archive-one":
        print(json.dumps(native_archive(root,runs,a.out.resolve(),a.fixture),sort_keys=True))
    else:
        write(a.out,native_evaluate(root,runs,a.fixture))

if __name__=="__main__":
    main()
