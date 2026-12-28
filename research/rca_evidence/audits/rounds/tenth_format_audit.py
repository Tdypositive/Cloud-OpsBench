"""Align all tenth-round native steps to charged requests; classify parser failures.
No raw prompts or responses exported; no provider calls or score changes.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def main(frozen,runs,out):
    sys.path.insert(0,str(frozen/"research/rca_evidence/runtime"))
    sys.path.insert(0,str(frozen/"agents/cloudops_skill_agent"))
    from native_main_experiment import arm_path
    from runtime.core import OutputParser
    from hashlib import sha256
    parser=OutputParser()
    rows=[]
    total=0
    all_finish=Counter()
    failed_finish=Counter()
    after_hold=0
    no_feedback=0
    next_without_feedback=0
    plan=read(runs/"plan.json")
    for assignment in plan["assignments"]:
        case=assignment["case"]
        for arm in assignment["arms"]:
            path=arm_path(runs,case,arm)
            trace=read(path/"trace.json")
            events=read(path/"reviews.json") if arm!="native_baseline" else []
            journal=[json.loads(s) for s in (path/"model.jsonl").read_text().splitlines() if s.strip()]
            numbered={a["model_call"] for e in events for a in e.get("review_attempts",[]) if type(a.get("model_call")) is int}
            diag=[r for r in journal if r["round"] not in numbered and r.get("request_kind")!="performance_semantic_shadow"]
            steps=trace["steps"]
            assert len(steps)==len(diag)
            held={e["round"] for e in events if e.get("decision")=="continue"}
            submitted={e["round"] for e in events}
            active=False
            for i,(s,r) in enumerate(zip(steps,diag,strict=True)):
                # Archived trace fields must identify the exact request.
                assert s["prompt"]==r["prompt"] and sha256(s["prompt"].encode()).hexdigest()==r["prompt_sha256"]
                assert s["raw_model_output"]==r["text"]
                total+=1
                finish=r.get("finish_reason")
                finish=finish if finish in {"stop","length","content_filter","tool_calls","function_call"} else "other"
                all_finish[finish]+=1
                if s.get("action_type")=="invalid":
                    result=parser.parse(r["text"])
                    err=s.get("error") or ""
                    reason=("missing_action_blocks" if err.startswith("Expected exactly one Action and Action Input block") else
                            "invalid_json_object" if err.startswith("Action Input is not a valid object") else
                            "invalid_object_or_trailing_text" if err.startswith("Action Input must be one JSON object with no trailing text") else "other")
                    assert reason=="other" or (result["type"]=="invalid" and result["error"]==err)
                    raw=r["text"]
                    usage=r.get("usage") or {}
                    has_feedback=("## ASRS diagnostic feedback\n" in r["prompt"] or "## ASRS held-draft obligations" in r["prompt"])
                    nxt=diag[i+1] if i+1<len(diag) else None
                    next_feedback=bool(nxt and ("## ASRS diagnostic feedback\n" in nxt["prompt"] or "## ASRS held-draft obligations" in nxt["prompt"]))
                    failed_finish[finish]+=1
                    after_hold+=active
                    no_feedback+=active and not has_feedback
                    next_without_feedback+=active and nxt is not None and not next_feedback
                    item={"case":case,"arm":arm,"step":s["step_id"],"request_round":r["round"],
                          "finish_reason":finish,"completion_tokens":usage.get("completion_tokens"),
                          "reason":reason,"response_chars":len(raw),
                          "has_action_line":bool(re.search(r"(?mi)^\s*(?:\*\*)?Action\s*:",raw)),
                          "has_action_input_line":bool(re.search(r"(?mi)^\s*(?:\*\*)?Action Input\s*:",raw)),
                          "active_held_draft":active,"feedback_present":has_feedback,
                          "next_diagnostic_exists":nxt is not None,"next_feedback_present":next_feedback,
                          "next_action_type":(steps[i+1]["action_type"] if nxt else None)}
                    rows.append(item)
                    print(json.dumps({"tenth_invalid_output":item},sort_keys=True))
                if s["step_id"] in submitted:
                    active=s["step_id"] in held
    summary={"aligned_native_requests":total,"native_invalid_outputs":len(rows),
             "all_finish_reasons":dict(all_finish),"invalid_finish_reasons":dict(failed_finish),
             "invalid_reason_counts":dict(Counter(r["reason"] for r in rows)),
             "invalid_after_held_draft":after_hold,"invalid_after_hold_without_feedback":no_feedback,
             "invalid_after_hold_next_request_without_feedback":next_without_feedback,
             "by_arm":{a:dict(Counter(r["finish_reason"] for r in rows if r["arm"]==a)) for a in plan["arms"]},
             "new_model_requests":0,"historical_score_changed":False}
    print(json.dumps({"tenth_format_summary":summary},sort_keys=True))
    out.write_text(json.dumps({"summary":summary,"rows":rows},indent=2,sort_keys=True))
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("frozen","runs","out"):
        p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.runs.resolve(),a.out.resolve())
