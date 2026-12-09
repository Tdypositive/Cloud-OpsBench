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

from observation_helpers import response_status

ARMS=("native_baseline","native_cdea","native_asrs","native_cdea_asrs")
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
    candidates,missing,planned=[],[],[]
    for item in plan["assignments"]:
        case=item["case"]
        if set(item["arms"])!=set(ARMS):
            raise ValueError("Expected four native factorial arms")
        for arm in item["arms"]:
            identity={"case":case,"arm":arm}
            planned.append(identity)
            path=runs/case/arm
            if not (path/"result.json").is_file():
                missing.append(dict(identity,status="missing_run",reason="missing_run"))
                continue
            result=read(path/"result.json")
            if result["case"]!=case:
                raise ValueError("Result case identity mismatch")
            identity=dict(identity,status=result["status"])
            p=packet(path,arm,result)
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
    destination.mkdir(parents=True,exist_ok=False,mode=0o700)
    write(destination/"review_packets.json",{"rubric":RUBRIC,"verdicts":sorted(VERDICTS),"packets":packets})
    write(destination/"private_mapping.json",{"planned":planned,"mapping":mapping,"missing":missing,
          "plan_id":plan["plan_id"]})
    write(destination/"review_template.json",{"reviews":[{"review_id":p["review_id"],
        "conditions":{k:{"verdict":None,"references":[],"rationale":""} for k in CONDITIONS},
        "limitations":""} for p in packets]})
    return {"exported":len(packets),"planned":len(planned),"missing":len(missing),
            "by_arm":dict(Counter(r["arm"] for r in mapping))}


def assess(directory,ratings,official):
    """All-planned denominators; unreviewed/missing are NOT positive.

    A fully supported local evidence rating is independent of the runtime
    gate. Accepts and rejected drafts are reported separately. Never use
    this score to change the official evaluator or the historical labels.
    """
    packets={p["review_id"]:p for p in read(directory/"review_packets.json")["packets"]}
    identity=read(directory/"private_mapping.json")
    mapping={p["review_id"]:p for p in identity["mapping"]}
    if set(packets)!=set(mapping):
        raise ValueError("Review mapping mismatch")
    scored={(r["case"],r["arm"]):r["metrics"]["JRA"] for r in official["per_case_metrics"]}
    planned={(r["case"],r["arm"]) for r in identity["planned"]}
    if len(planned)!=len(identity["planned"]) or not set(scored)<=planned:
        raise ValueError("Official score/cohort mismatch")
    counts={a:Counter() for a in ARMS}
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
