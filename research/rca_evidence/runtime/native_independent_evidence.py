"""Strategy-blinded review of native factorial evidence (offline, no model).

Reconstruct baseline evidence from its unchanged trace. Treatments include
actual automatic receipts as well as native reads. Never expose labels,
arm, acceptance, internal validator results, model rationale, or source
step numbering to a reviewer. Preserve original archives unchanged.
"""
from collections import Counter,defaultdict
from hashlib import sha256
import json
from pathlib import Path
import random
import re
import shutil

from native_main_experiment import ARMS, FLAGS, arm_path, arm_record, digest
from observation_helpers import response_status
from run_development import validate_configuration

R1_ARMS=ARMS[:2]
CONDITIONS=("B","M","L","D")
VERDICTS={"supported","refuted","unknown","conflict"}
RUBRIC={
    "B":"Evidence establishes the exact fault object and relevant scope, not merely a similar name.",
    "M":"Positive observed evidence supports the proposed failure mechanism, not just a symptom or absence of data.",
    "L":"Observed mechanism explains the captured affected behavior through a scoped, supported linkage. Do not require unavailable intervention or invent causal order.",
    "D":"Observed material alternative explanations and conflicts are adequately addressed for this local attribution. Unknown global alternatives are retained as limits, not assumed refuted. No global exclusion claim.",
    "limits":"Record material limitations and remaining uncertainty. Missing, failed or unobserved returns cannot prove absence. Duplicate observations are not independent evidence."
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8")



def unique_rows(rows,key,message):
    if not isinstance(rows,list):
        raise ValueError(message)
    result={}
    for row in rows:
        identity=key(row) if isinstance(row,dict) else None
        if identity is None or identity in result:
            raise ValueError(message)
        result[identity]=row
    return result


def valid_plan_id(value):
    return isinstance(value,str) and re.fullmatch(r"[0-9a-f]{64}",value) is not None


def case_id(case):
    return isinstance(case,str) and re.fullmatch(r"boutique/[a-z_]+/[0-9]+",case) is not None


def key_for_arm(row):
    case,arm=row.get("case"),row.get("arm")
    return (case,arm) if case_id(case) and arm in ARMS else None


def allowed_arms(value):
    # Only the explicitly supported factorial and R1 designs; not every
    # subset accepted by the experiment runner is an evidence comparison.
    for arms in (R1_ARMS,ARMS):
        if isinstance(value,list) and len(value)==len(arms) and all(a in value for a in arms):
            return arms
    raise ValueError("Expected native R1 or four factorial arms")


def review_key(row):
    rid=row.get("review_id")
    return rid if isinstance(rid,str) and re.fullmatch(r"R[0-9]{5,}",rid) else None


def planned_keys(plan):
    fields={k:v for k,v in plan.items() if k!="plan_id"}
    if (type(plan.get("schema")) is not int or plan["schema"]!=1
            or plan.get("purpose")!="native_main_development_only_not_confirmatory"
            or not valid_plan_id(plan.get("plan_id")) or digest(fields)!=plan["plan_id"]):
        raise ValueError("Invalid native plan identity")
    if (not isinstance(plan.get("code_revision"),str)
            or not re.fullmatch(r"[0-9a-f]{40}",plan["code_revision"])
            or not all(valid_plan_id(plan.get(k)) for k in ("protocol_sha256","cohort_sha256"))
            or any(not isinstance(plan.get(k),dict) or not plan[k]
                   for k in ("native_source_fingerprint","research_source_fingerprint"))
            or type(plan.get("seed")) is not int or type(plan.get("automatic_retries")) is not int
            or plan["automatic_retries"]!=0 or type(plan.get("provider_timeout_seconds")) is not int
            or plan["provider_timeout_seconds"]<=0
            or not isinstance(plan.get("settings"),dict)):
        raise ValueError("Incomplete native plan provenance or configuration")
    validate_configuration(plan.get("model"),plan.get("temperature"),plan.get("qwen"),plan["settings"])
    if (not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*",plan["model"]) or ".." in plan["model"]
            or plan["settings"]["tools"]!=plan["settings"]["models"]):
        raise ValueError("Invalid native model path or execution bounds")
    arms=allowed_arms(plan.get("arms"))
    flags=plan.get("arm_flags")
    expected={a:dict(cdea=FLAGS[a][0],asrs=FLAGS[a][1]) for a in arms}
    if not isinstance(flags,dict) or digest(flags)!=digest(expected):
        raise ValueError("Native plan arm flags differ")
    items=unique_rows(plan.get("assignments"),
        lambda row: row["case"] if case_id(row.get("case")) else None,
        "Invalid or duplicate native case")
    if not items:
        raise ValueError("Native plan has no cases")
    planned=[]
    for case,item in items.items():
        files=item.get("files")
        if not isinstance(files,dict) or not valid_plan_id(files.get("tool_cache.json")):
            raise ValueError("Invalid frozen case fingerprint")
        if allowed_arms(item.get("arms"))!=arms:
            raise ValueError("Native assignment arms differ from plan")
        planned.extend(dict(case=case,arm=arm) for arm in item["arms"])
    return arms,planned


def official_scores(official,plan_id,planned,run_records):
    diagnostics=official.get("diagnostics")
    if (official.get("scope")!="official_evaluator_unchanged_native_main_traces_development_only"
            or not isinstance(diagnostics,dict)
            or diagnostics.get("scope")!="native_main_development_label_free"
            or diagnostics.get("plan_id")!=plan_id
            or official.get("planned_cases")!=len({case for case,_ in planned})
            or diagnostics.get("planned_runs")!=len(planned)):
        raise ValueError("Official source or plan identity differs")
    runs=unique_rows(diagnostics.get("runs"),key_for_arm,"Invalid or duplicate official diagnostic run")
    if {key:(r.get("status"),digest(r)) for key,r in runs.items()}!=run_records:
        raise ValueError("Official diagnostics differ from validated run records")
    rows=unique_rows(official.get("per_case_metrics"),key_for_arm,"Invalid or duplicate official score")
    if not set(rows)<=run_records.keys():
        raise ValueError("Official score outside verified runs")
    scored={}
    for key,row in rows.items():
        metrics=row.get("metrics")
        jra=metrics.get("JRA") if isinstance(metrics,dict) else None
        if type(jra) not in (int,float) or jra not in (0,1) or (jra==1 and run_records[key][0]!="accept"):
            raise ValueError("Invalid official joint accuracy")
        scored[key]=jra
    return scored


def receipt(tool,args,raw,error):
    return {"tool":tool,"arguments":args,"observation":raw or "",
            "status":"error" if error else response_status(raw),"error":error}


def observations(path,arm,trace):
    native=[receipt(s["action_name"],s["action_input"],s.get("observation"),s.get("error"))
            for s in trace["steps"] if s["action_type"]=="tool"]
    if arm=="native_baseline":
        return native
    rows,ledger=read(path/"observations.json"),read(path/"ledger.json")
    if len(rows)!=len(ledger) or len({r["step"] for r in rows})!=len(rows):
        raise ValueError("Missing or duplicate receipt")
    output=[]
    for row,e in zip(rows,ledger,strict=True):
        if (row["step"]!=e["step"] or row["tool"]!=e["tool"] or row["arguments"]!=e["args"]
                or row["error"]!=e["error"] or row["status"]!=e["status"]
                or sha256(row["observation"].encode()).hexdigest()!=row["observation_sha256"]
                or row["observation_sha256"]!=e["observation_sha256"]):
            raise ValueError("Receipt provenance mismatch")
        output.append({k:row[k] for k in ("tool","arguments","observation","status","error")})
    # Native successful/failed tool receipts must be byte-identical, in
    # order. Internal/reused requests are not independent tool results.
    # Budget-blocked attempts may be excluded from the ledger.
    trace_by_ref={s["step_id"]:s for s in trace["steps"] if s["action_type"]=="tool"}
    for row in rows:
        if row["step"]>0:
            step=trace_by_ref.get(row["step"])
            if step is None or receipt(step["action_name"],step["action_input"],step.get("observation"),step.get("error"))!={k:row[k] for k in ("tool","arguments","observation","status","error")}:
                raise ValueError("Native trace and receipt differ")
    expected={s["step_id"] for s in trace["steps"] if s["action_type"]=="tool"
              and s.get("error")!="Shared tool budget exhausted"}
    actual={r["step"] for r in rows if r["step"]>0 and r["error"]!="Shared tool budget exhausted"}
    if expected!=actual:
        raise ValueError("Missing native tool receipt")
    return output


def packet(path,arm,result):
    trace=read(path/"trace.json")
    if result["status"]=="accept":
        predictions=result["predictions"]
        final=json.loads(trace["final_answer"])
        if final["top_3_predictions"]!=predictions or trace["stop_reason"]!="submit":
            raise ValueError("Accepted candidate differs from native output")
    else:
        predictions=[]
        if arm!="native_baseline":
            for event in reversed(read(path/"reviews.json")):
                draft=event.get("draft") or {}
                if draft.get("top_3_predictions"):
                    predictions=draft["top_3_predictions"]
                    break
    if not predictions:
        return None
    rows=observations(path,arm,trace)
    # Exact payload duplicates only. Different scopes, contradictory
    # returns and errors are retained. No semantic compression.
    unique={}
    for row in rows:
        key=json.dumps(row,sort_keys=True,ensure_ascii=False)
        unique.setdefault(key,row)
    return {"reported_symptom":trace["question"],
            "candidate":{k:predictions[0][k] for k in ("fault_object","root_cause")},
            "observations":[{"ref":f"O{i:03d}",**row} for i,row in enumerate(unique.values(),1)]}


def export(runs,destination,seed=20261208):
    plan=read(runs/"plan.json")
    arms,planned=planned_keys(plan)
    candidates,missing=[],[]
    for identity in planned:
        case,arm=identity["case"],identity["arm"]
        path=arm_path(runs,case,arm)
        # Validate the archived execution, exact native trace and receipt
        # journal without requiring this checkout to be the run's old commit.
        # Use the scorer's label-free arm validation without scoring.
        record=arm_record(path,case,arm,plan,allow_fixture=False)
        if record is None:
            missing.append(dict(identity,status="missing_run",reason="missing_run"))
            continue
        if not isinstance(record.get("status"),str) or record["status"] in {"","missing_run"}:
            raise ValueError("Invalid native run status")
        identity=dict(identity,status=record["status"],native_record_sha256=digest(record))
        p=packet(path,arm,read(path/"result.json"))
        if p is None:
            missing.append(dict(identity,reason="no_candidate"))
            continue
        candidates.append((p,identity))
    random.Random(seed).shuffle(candidates)
    packets,mapping=[],[]
    for i,(p,identity) in enumerate(candidates,1):
        rid=f"R{i:05d}"
        packets.append(dict(p,review_id=rid))
        mapping.append(dict(identity,review_id=rid))
    public={"rubric":RUBRIC,"verdicts":sorted(VERDICTS),"packets":packets}
    private={"planned":planned,"mapping":mapping,"missing":missing,
             "plan_id":plan["plan_id"],"arms":list(arms)}
    private["packet_binding"]=digest({"public":public,"private":private})
    template={"reviews":[{"review_id":p["review_id"],
        "conditions":{k:{"verdict":None,"references":[],"rationale":""} for k in CONDITIONS},
        "limitations":""} for p in packets]}
    destination.mkdir(parents=True,exist_ok=False,mode=0o700)
    try:
        write(destination/"review_packets.json",public)
        write(destination/"review_template.json",template)
        # This private join file is the final publication step.
        write(destination/"private_mapping.json",private)
    except BaseException:
        shutil.rmtree(destination)
        raise
    return {"exported":len(packets),"planned":len(planned),"missing":len(missing),
            "by_arm":dict(Counter(r["arm"] for r in mapping))}


def assess(directory,ratings,official):
    """All-planned denominators; unreviewed/missing are NOT positive.

    Re-export legacy packets without a private packet binding from their
    native archive before assessment; the official evaluator is unchanged.

    A fully supported local evidence rating is independent of the runtime
    gate. Accepts and rejected drafts are reported separately. Never use
    this score to change the official evaluator or the historical labels.
    """
    public=read(directory/"review_packets.json")
    identity=read(directory/"private_mapping.json")
    binding=identity.pop("packet_binding",None)
    if (not valid_plan_id(identity.get("plan_id"))
            or binding!=digest({"public":public,"private":identity})):
        raise ValueError("Unbound review package; export again from the native archive")
    arms=allowed_arms(identity.get("arms"))
    packets=unique_rows(public.get("packets"),review_key,"Invalid or duplicate blind packet")
    mapping=unique_rows(identity.get("mapping"),review_key,"Invalid or duplicate review mapping")
    if set(packets)!=set(mapping):
        raise ValueError("Review mapping mismatch")
    planned=unique_rows(identity.get("planned"),key_for_arm,"Invalid or duplicate planned arm")
    covered=unique_rows([*mapping.values(),*identity["missing"]],key_for_arm,
                        "Invalid or duplicate review assignment")
    if (not planned or set(covered)!=set(planned)
            or set(planned)!={(case,arm) for case,_ in planned for arm in arms}):
        raise ValueError("Evidence mapping does not cover the frozen design")
    if any(not isinstance(m.get("status"),str) or not m["status"] for m in covered.values()):
        raise ValueError("Invalid review run status")
    run_records={}
    for key,m in covered.items():
        status,stamp=m["status"],m.get("native_record_sha256")
        if status=="missing_run":
            if stamp is not None:
                raise ValueError("Unexpected native record for a missing run")
        else:
            if not valid_plan_id(stamp):
                raise ValueError("Missing native run record binding")
            run_records[key]=(status,stamp)
    # Compare all diagnostics the official scorer saves. The record has
    # no authenticated attempt ID or trace hash; identical diagnostic metadata
    # remains indistinguishable, so use the same frozen archive for both steps.
    scored=official_scores(official,identity["plan_id"],planned,run_records)
    counts={a:Counter() for a in arms}
    for c,a in planned:
        counts[a]["planned"]+=1
    seen=set()
    for row in ratings["reviews"]:
        rid=row["review_id"]
        if rid not in packets or rid in seen or set(row["conditions"])!=set(CONDITIONS):
            raise ValueError("Invalid or duplicate review")
        seen.add(rid)
        available={r["ref"] for r in packets[rid]["observations"] if r["status"]=="observed" and not r["error"]}
        if not isinstance(row["limitations"],str) or not row["limitations"].strip():
            raise ValueError("Explicit review limitations required")
        for k,judgment in row["conditions"].items():
            if (judgment["verdict"] not in VERDICTS or not isinstance(judgment["references"],list)
                    or not set(judgment["references"])<=available or not judgment["rationale"].strip()
                    or (judgment["verdict"] in {"supported","refuted","conflict"} and not judgment["references"])):
                raise ValueError("Invalid condition-specific evidence reference")
        m=mapping[rid]
        a=counts[m["arm"]]
        qualified=all(j["verdict"]=="supported" for j in row["conditions"].values())
        a["reviewed_drafts"]+=1
        a["qualified_drafts"]+=qualified
        for k,j in row["conditions"].items():
            a[k+"_"+j["verdict"]]+=1
        if m["status"]=="accept":
            a["reviewed_accepts"]+=1
            a["qualified_accepts"]+=qualified
            jra=scored.get((m["case"],m["arm"]))
            a["reviewed_scored_accepts"]+=jra is not None
            a["correct_and_qualified_accepts"]+=qualified and jra==1
            a["qualified_accepts_missing_official_score"]+=qualified and jra is None
        else:
            a["reviewed_unaccepted_drafts"]+=1
            a["qualified_unaccepted_drafts"]+=qualified
    for rid,m in mapping.items():
        a=counts[m["arm"]]
        a["exported_drafts"]+=1
        a["unreviewed_drafts"]+=rid not in seen
        if m["status"]=="accept":
            a["exported_accepts"]+=1
            a["unreviewed_accepts"]+=rid not in seen
    for m in identity["missing"]:
        counts[m["arm"]]["missing_packets"]+=1
        counts[m["arm"]]["missing_runs"]+=m["status"]=="missing_run"
        counts[m["arm"]]["accepted_missing_packets"]+=m["status"]=="accept"
    result={}
    for arm,a in counts.items():
        n=a["planned"]
        unknown=a["unreviewed_accepts"]+a["missing_runs"]+a["accepted_missing_packets"]
        result[arm]=dict(a,qualified_accepts_all_planned_lower=a["qualified_accepts"]/n if n else None,
            qualified_accepts_all_planned_upper=min(n,a["qualified_accepts"]+unknown)/n if n else None,
            correct_and_qualified_all_planned_lower=a["correct_and_qualified_accepts"]/n if n else None,
            correct_and_qualified_all_planned_upper=min(n,a["correct_and_qualified_accepts"]+unknown+a["qualified_accepts_missing_official_score"])/n if n else None,
            reviewed_accept_qualification_rate=a["qualified_accepts"]/a["reviewed_accepts"] if a["reviewed_accepts"] else None,
            incomplete_evaluation_count=unknown)
    return {"scope":"independent_local_evidence_not_ASRS_acceptance_or_global_causal_proof",
            "arms":result,"reviewed":len(seen),"exported":len(packets)}


if __name__=="__main__":
    import argparse
    p=argparse.ArgumentParser(description=__doc__)
    commands=p.add_subparsers(dest="command",required=True)
    e=commands.add_parser("export")
    e.add_argument("--runs",type=Path,required=True)
    e.add_argument("--destination",type=Path,required=True)
    e.add_argument("--seed",type=int,default=20261208)
    s=commands.add_parser("assess")
    s.add_argument("--directory",type=Path,required=True)
    s.add_argument("--ratings",type=Path,required=True)
    s.add_argument("--official",type=Path,required=True)
    s.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    if args.command=="export":
        print(json.dumps(export(args.runs,args.destination,args.seed)))
    else:
        result=assess(args.directory,read(args.ratings),read(args.official))
        write(args.out,result)
        print(json.dumps({"scope":result["scope"],"reviewed":result["reviewed"],"exported":result["exported"]}))
