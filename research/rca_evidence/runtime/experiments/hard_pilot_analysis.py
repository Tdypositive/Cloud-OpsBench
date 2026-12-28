"""Frozen Hard development analysis. No provider requests or diagnostic changes."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import random
from statistics import mean
import subprocess
import sys
from tempfile import TemporaryDirectory
import os

from native_main_experiment import ROOT,ARMS,CONTRASTS,FLAGS,digest,verify_plan,envelope,read
from native_independent_evidence import RUBRIC,CONDITIONS,VERDICTS,observations

PROTOCOL=ROOT/"research/rca_evidence/archive/native_pilots/HARD_DEVELOPMENT_PROTOCOL.md"
SEED=20261209
RESAMPLES=10000
PROCESS=("MC","EOC","ECR","EE")
PRIMARY=("JRA","CA","FA")


def write_new(path,value):
    with Path(path).open("x",encoding="utf-8") as f:
        json.dump(value,f,indent=2,sort_keys=True,ensure_ascii=False)


def freeze(plan,cohort_path):
    verify_plan(ROOT,plan)
    cohort=read(cohort_path)
    cases=[x["case"] for x in plan["assignments"]]
    from expanded_native_cohort import TARGETED_THREE
    if (len(cases)!=3 or set(cases)!=set(cohort["cases"]) or set(cases)!=set(TARGETED_THREE)
            or cohort.get("provenance",{}).get("selection")!="targeted_three_round9_regression_probes"
            or cohort.get("provenance",{}).get("parent_case_count")!=12
            or cohort.get("provenance",{}).get("all_selected_previously_evaluated") is not True
            or Counter(c.split("/")[1] for c in cases)!={"codedefect":2,"performance":1}
            or plan["cohort_sha256"]!=sha256(cohort_path.read_bytes()).hexdigest()
            or plan["model"]!="qwen3.8-flash" or plan["temperature"]!=0.6
            or plan["qwen"] is not True or plan["seed"]!=SEED
            or plan["settings"]!={"tools":200,"models":200,"diagnostic_tokens":2048,"review_tokens":2048}
            or tuple(plan["arms"])!=ARMS or plan["automatic_retries"]!=0
            or plan["provider_timeout_seconds"]!=60):
        raise ValueError("Hard development configuration differs")
    body={"schema":1,"purpose":"hard_development_not_confirmatory",
          "plan_id":plan["plan_id"],"revision":plan["code_revision"],
          "cohort_sha256":plan["cohort_sha256"],"protocol_sha256":sha256(PROTOCOL.read_bytes()).hexdigest(),
          "cohort_case_set_digest":digest(sorted(cases)),"model":plan["model"],
          "temperature":plan["temperature"],"settings":plan["settings"],
          "official_accuracy":list(PRIMARY),"independent_evidence_conditions":list(CONDITIONS),
          "independent_rubric":RUBRIC,"independent_verdicts":sorted(VERDICTS),
          "paired_contrasts":[list(x) for x in CONTRASTS],"paired_bootstrap":{"seed":SEED,"resamples":RESAMPLES,"interval":0.95,"scope":"descriptive_development_only"},
          "planned_cases":len(cases),"planned_runs":len(cases)*len(ARMS),"maximum_model_requests":envelope(plan)["maximum_model_requests"],
          "maximum_charged_tools":envelope(plan)["maximum_charged_tools"]}
    return dict(body,analysis_id=digest(body))


def paired_interval(deltas):
    if not deltas:
        return None
    rng=random.Random(SEED)
    n=len(deltas)
    values=sorted(sum(rng.choice(deltas) for _ in range(n))/n for _ in range(RESAMPLES))
    return {"paired_cases":n,"mean":mean(deltas),"improved":sum(d>0 for d in deltas),
            "unchanged":sum(d==0 for d in deltas),"worsened":sum(d<0 for d in deltas),
            "descriptive_percentile_interval":[values[int(.025*RESAMPLES)],values[int(.975*RESAMPLES)-1]]}


def analyze(root,runs,official):
    """Separate supplementary full-receipt scores and paired accuracy.
    
    Use only previously scored, validated arms; missing arms remain missing.
    Do not use score labels during diagnosis or call the tools again.
    """
    plan=read(runs/"plan.json")
    cases=[x["case"] for x in plan["assignments"]]
    planned={(c,a) for c in cases for a in ARMS}
    metrics={(r["case"],r["arm"]):r["metrics"] for r in official["per_case_metrics"]}
    completed={(r["case"],r["arm"]):r for r in official["diagnostics"]["runs"]}
    if (len(metrics)!=len(official["per_case_metrics"]) or len(completed)!=len(official["diagnostics"]["runs"])
            or not set(metrics)<=set(completed)<=planned or official["diagnostics"]["plan_id"]!=plan["plan_id"]):
        raise ValueError("Analysis plan/result mismatch")
    sys.path.insert(0,str(root/"agents/cloudops_skill_agent"))
    from evaluation import process_scores
    rows=[]
    for (case,arm),m in sorted(metrics.items()):
        path=runs/case/arm
        trace=read(path/"trace.json")
        result=read(path/"result.json")
        verified=observations(path,arm,trace)
        _,category,name=case.split("/")
        labels=root/"process-label/boutique"/category
        flags={"disable_getalerts_credit":category=="performance" and m["CA"]<1}
        original=process_scores(labels,name,trace,**flags)
        if any(abs(original[k]-m[k])>1e-12 for k in PROCESS):
            raise ValueError("Official native process scores did not reproduce")
        auto=0
        blocked=0
        if arm=="native_baseline":
            full=trace
        else:
            raw=read(path/"observations.json")
            if len(raw)!=len(verified):
                raise ValueError("Full receipt provenance mismatch")
            # Uncharged budget-blocked attempts are not acquired receipts.
            # Retain every charged return, including errors and unknowns.
            acquired=[r for r in raw if r["error"]!="Shared tool budget exhausted"]
            blocked=sum(s.get("action_type")=="tool" and s.get("error")=="Shared tool budget exhausted" for s in trace["steps"])
            auto=sum(r["step"]<0 for r in acquired)
            if len(acquired)!=result["tools"]:
                raise ValueError("Full receipt charged tool accounting mismatch")
            full={"steps":[{"action_type":"tool","action_name":r["tool"],"action_input":r["arguments"],
                           "observation":r["observation"],"error":r["error"]} for r in acquired]}
        full_score=process_scores(labels,name,full,**flags)
        if not auto and not blocked and full_score!=original:
            raise ValueError("No-automatic-read score differs")
        accepted=result["status"]=="accept"
        if accepted:
            outcome=("correct_accept" if m["JRA"]==1 else "wrong_accept")
            flag=outcome+("_complete_annotated_path" if full_score["ECR"]==1 else "_incomplete_annotated_path")
        else:
            flag="not_accepted"
        rows.append({"case":case,"arm":arm,"official_native_process":original,
                     "supplementary_full_receipt_process":full_score,"automatic_reads":auto,
                     "uncharged_blocked_native_actions":blocked,"outcome_witness":flag})
    paired={}
    for left,right in CONTRASTS:
        matched=[c for c in cases if (c,left) in metrics and (c,right) in metrics]
        paired[left+"->"+right]={m:paired_interval([metrics[c,right][m]-metrics[c,left][m] for c in matched])
                                 for m in PRIMARY}
    common=[c for c in cases if all((c,a) in metrics for a in ARMS)]
    interaction={m:paired_interval([metrics[c,ARMS[3]][m]-metrics[c,ARMS[1]][m]
                     -metrics[c,ARMS[2]][m]+metrics[c,ARMS[0]][m] for c in common]) for m in PRIMARY}
    summaries={}
    for arm in ARMS:
        selected=[r for r in rows if r["arm"]==arm]
        summaries[arm]={"planned":len(cases),"scored":len(selected),
            "outcome_witnesses":dict(Counter(r["outcome_witness"] for r in selected)),
            "official_native_process":{k:mean(r["official_native_process"][k] for r in selected) if selected else None for k in PROCESS},
            "supplementary_full_receipt_process":{k:mean(r["supplementary_full_receipt_process"][k] for r in selected) if selected else None for k in PROCESS}}
    return {"plan_id":plan["plan_id"],"scope":"descriptive_development_only_not_semantic_error_adjudication",
            "planned":len(planned),"completed":len(completed),"scored":len(metrics),"common_scored_cases":len(common),
            "paired_accuracy":paired,"paired_interaction":interaction,"full_receipt_rows":rows,
            "arms":summaries,"independent_evidence_ratings_collected":0,"new_model_requests":0,"new_tool_calls":0}


def seal_reviews(directory,out):
    """Two encrypted files: blinded inputs versus confidential mapping."""
    secret=os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE","")
    if len(secret)<16 or "\n" in secret or "\r" in secret:
        raise ValueError("Independent archive passphrase required")
    out.mkdir(mode=0o700,exist_ok=False)
    report={}
    with TemporaryDirectory() as tmp:
        base=Path(tmp)
        blinded=base/"blinded.json"
        write_new(blinded,{"packets":read(directory/"review_packets.json"),
                           "template":read(directory/"review_template.json")})
        for name,plain in (("blinded.json.gpg",blinded),("mapping.json.gpg",directory/"private_mapping.json")):
            dest=out/name
            cmd=["gpg","--homedir",tmp,"--batch","--no-tty","--pinentry-mode","loopback","--passphrase-fd","0"]
            env={"PATH":os.environ.get("PATH","/usr/bin:/bin")}
            subprocess.run(cmd+["--symmetric","--cipher-algo","AES256","--output",str(dest),str(plain)],
                           input=(secret+"\n").encode(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env,check=True)
            data=subprocess.run(cmd+["--decrypt",str(dest)],input=(secret+"\n").encode(),
                           stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=env,check=True).stdout
            if data!=plain.read_bytes():
                raise ValueError("Encrypted review roundtrip differs")
            report[name]=sha256(dest.read_bytes()).hexdigest()
    return report


def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("freeze")
    a.add_argument("--plan",type=Path,required=True)
    a.add_argument("--cohort",type=Path,required=True)
    a.add_argument("--out",type=Path,required=True)
    b=sub.add_parser("analyze")
    b.add_argument("--runs",type=Path,required=True)
    b.add_argument("--score",type=Path,required=True)
    b.add_argument("--out",type=Path,required=True)
    c=sub.add_parser("seal-reviews")
    c.add_argument("--directory",type=Path,required=True)
    c.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    if a.command=="freeze":
        value=freeze(read(a.plan),a.cohort)
        write_new(a.out,value)
        print(json.dumps({"hard_analysis_contract":{"analysis_id":value["analysis_id"],"plan_id":value["plan_id"],
                  "revision":value["revision"],"planned_runs":value["planned_runs"],"new_model_requests":0}}))
    elif a.command=="analyze":
        value=analyze(ROOT,a.runs,read(a.score))
        write_new(a.out,value)
        print(json.dumps({k:value[k] for k in ("planned","completed","scored","common_scored_cases","new_model_requests")}))
    else:
        print(json.dumps({"sealed_review_sha256":seal_reviews(a.directory,a.out),"plaintext_uploaded":False}))


if __name__=="__main__":
    main()
