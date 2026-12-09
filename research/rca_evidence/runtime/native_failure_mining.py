"""Mine auditable structural failure witnesses from actual native trajectories.

Do not infer semantic misinterpretation or unsupported reasoning from tool
counts, gate rejection, correctness or a missing milestone alone. Those
claims require reviewing the original model response and preceding evidence.
All source text remains private; public output consists of structural codes,
indices and counts. No provider requests, new tool executions or score edits.
"""
import argparse
from collections import Counter,defaultdict
from hashlib import sha256
import json
from pathlib import Path
import sys

ARMS=("native_baseline","native_cdea","native_asrs","native_cdea_asrs")
CODEBOOK={
    "repeat_exact_observed_receipt":"Repeated successful tool/argument/payload identity; not proof the read was unnecessary in context.",
    "correct_incomplete_official_path":"Correct accepted diagnosis but official full-receipt ECR is zero; annotation gap possible.",
    "incorrect_complete_official_path":"Wrong accepted diagnosis with ECR one; interpretation failure requires semantic review.",
    "incorrect_incomplete_official_path":"Wrong accepted diagnosis with ECR zero; omission is a possibility, not yet a causal explanation.",
    "correct_draft_held":"Correct terminal draft not accepted; not automatically an erroneous rejection.",
    "correct_held_reachable":"Correct held draft reaches current deterministic review eligibility in retrospective actual snapshot follow-up; not live recovery.",
    "correct_held_unresolved":"Correct held draft remains ineligible in bounded follow-up; may reflect observation or method limits.",
    "unvalidated_semantic_attribution":"Recorded semantic assessment did not justify acceptance; absence of a positive verdict is not evidence of a model error."
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def rows(path,key):
    result={}
    for line in path.read_text(encoding="utf-8").splitlines():
        # Native snapshot tools can print diagnostic console lines into
        # the reachability stream. Only structured audit rows are inputs.
        # Malformed JSON objects fail closed; exact case/arm coverage is
        # checked by mine(), so a missing row cannot be silently accepted.
        if not line.lstrip().startswith("{"):
            continue
        row=json.loads(line).get(key)
        if row:
            k=(row["case"],row["arm"])
            if k in result:
                raise ValueError("Duplicate case/arm audit row")
            result[k]=row
    return result


def receipt_witnesses(receipts):
    seen={}
    repeated=[]
    for index,r in enumerate(receipts,1):
        if r.get("status")!="observed" or r.get("error"):
            continue
        raw=r["observation"]
        key=(r["tool"],json.dumps(r["arguments"],sort_keys=True,ensure_ascii=False),sha256(raw.encode()).hexdigest())
        if key in seen:
            repeated.append({"receipt_index":index,"first_receipt_index":seen[key]})
        else:
            seen[key]=index
    return repeated


def mine(runs,aggregate,prior,prefix,reach,process,private_out):
    from native_independent_evidence import observations
    previous={(r["case"],r["arm"]):r for r in read(prior)["eighth_native_audit"]["rows"]}
    prefixes=rows(prefix,"quality_prefix_row")
    follow=rows(reach,"quality_reachability_row")
    proc=rows(process,"full_process_row")
    scores={(r["case"],r["arm"]):r["metrics"] for r in read(aggregate/"score.json")["per_case_metrics"]}
    expected={(a["case"],arm) for a in read(runs/"plan.json")["assignments"] for arm in a["arms"]}
    if any(set(x)!=expected for x in (previous,prefixes,follow,proc,scores)):
        raise ValueError("Incomplete matched trajectory evidence")
    summaries=defaultdict(Counter)
    packets=[]
    for case,arm in sorted(expected):
        key=(case,arm)
        path=runs/case/arm
        result=read(path/"result.json")
        trace=read(path/"trace.json")
        journal=[json.loads(s) for s in (path/"model.jsonl").read_text().splitlines() if s.strip()]
        receipts=observations(path,arm,trace)
        for req in journal:
            if sha256(req["prompt"].encode()).hexdigest()!=req["prompt_sha256"]:
                raise ValueError("Prompt provenance mismatch")
        events=read(path/"reviews.json") if arm!="native_baseline" else []
        advice=read(path/"advice.json") if arm!="native_baseline" else []
        repeated=receipt_witnesses(receipts)
        correct=scores[key]["JRA"]==1
        accepted=result["status"]=="accept"
        draft_correct=previous[key].get("terminal",{}).get("draft_correct")
        closure=proc[key]["supplementary_full_receipt_process"]["ECR"]==1
        flags=[]
        if repeated:
            flags.append("repeat_exact_observed_receipt")
        if accepted:
            if correct and not closure:
                flags.append("correct_incomplete_official_path")
            if not correct:
                flags.append("incorrect_complete_official_path" if closure else "incorrect_incomplete_official_path")
        if not accepted and draft_correct is True:
            flags.extend(["correct_draft_held","correct_held_reachable" if follow[key]["gate_eligible"] else "correct_held_unresolved"])
        sem=previous[key].get("terminal",{})
        if sem.get("semantic_status")=="structurally_valid_semantic_assessment" and sem.get("semantic_verdict")=="undetermined":
            flags.append("unvalidated_semantic_attribution")
        counts=summaries[arm]
        counts["runs"]+=1
        counts["accepted_correct"]+=accepted and correct
        counts["accepted_wrong"]+=accepted and not correct
        counts["unaccepted"]+=not accepted
        counts["model_requests"]+=len(journal)
        counts["receipt_count"]+=len(receipts)
        counts["repeated_exact_receipts"]+=len(repeated)
        counts.update(flags)
        # Keep exact chronology and complete raw model requests/responses for
        # human semantic coding in encrypted private storage, not public logs.
        packets.append({"case":case,"arm":arm,"trace":trace,"model_journal":journal,
                        "receipts":receipts,"reviews":events,"advice":advice,
                        "structural_flags":flags,"repeat_witnesses":repeated,
                        "official_outcome":scores[key],"full_receipt_process":proc[key],
                        "retrospective_reachability":follow[key],
                        "semantic_review":{"status":"not_reviewed","first_material_error_step":None,
                            "failure_family":None,"response_quote":None,"preceding_evidence_refs":[],
                            "explanation":None,"alternative_explanation":None}})
        print(json.dumps({"failure_mining_row":{"case":case,"arm":arm,"accepted":accepted,
            "official_jra":scores[key]["JRA"],"full_receipt_ecr":int(closure),
            "structural_flags":flags,"repeat_count":len(repeated),
            "first_repeat":repeated[0] if repeated else None,
            "semantic_coding":"pending_independent_review"}}))
    with private_out.open("x",encoding="utf-8") as f:
        json.dump({"codebook":CODEBOOK,"packets":packets},f,ensure_ascii=False)
    print(json.dumps({"failure_mining_summary":{"arms":{a:dict(summaries[a]) for a in ARMS},
        "complete_runs":len(packets),"semantic_coded_runs":0,"new_model_requests":0,
        "new_tool_calls":0,"scope":"structural_witnesses_not_semantic_failure_labels"}}))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    for key in ("runs","aggregate","prior","prefix","reach","process","private-out"):
        p.add_argument("--"+key,type=Path,required=True)
    a=p.parse_args()
    mine(a.runs,a.aggregate,a.prior,a.prefix,a.reach,a.process,a.private_out)
