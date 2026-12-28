"""Classify observed ASRS refusals and incomplete review responses offline."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

def read(p): return json.loads(p.read_bytes())

def main(runs,out):
    plan=read(runs/"plan.json")
    rows=[]
    for assignment in plan["assignments"]:
        case=assignment["case"]
        for arm in ("native_asrs","native_cdea_asrs"):
            path=runs/case/arm
            if not (path/"result.json").is_file():
                continue
            result=read(path/"result.json")
            events=read(path/"reviews.json")
            journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
            assert len(journal)==result["model_calls"]
            numbered={a["model_call"] for e in events for a in e.get("review_attempts",[]) if type(a.get("model_call")) is int}
            requests=[]
            for r in journal:
                assert sha256(r["prompt"].encode()).hexdigest()==r["prompt_sha256"]
                kind="semantic" if r.get("request_kind")=="performance_semantic_shadow" else "numbered" if r["round"] in numbered else "diagnostic"
                u=r.get("usage") or {}
                details=u.get("completion_tokens_details") or {}
                requests.append({"round":r["round"],"kind":kind,"status":r["status"],"finish_reason":r.get("finish_reason"),
                    "output_tokens":u.get("completion_tokens"),"reasoning_tokens":details.get("reasoning_tokens"),
                    "visible_chars":len(r.get("text") or ""),"input_tokens":u.get("prompt_tokens")})
            evaluations=[]
            for e in events:
                g=e.get("asrs_decision") or {}
                shadow=e.get("performance_semantic_shadow") or {}
                sem=e.get("semantic_stop_shadow") or e.get("semantic_stop") or {}
                evaluations.append({"decision":e.get("decision"),"step":e.get("round"),
                    "gate_status":g.get("terminal_status"),"blocked_by":g.get("blocked_by"),
                    "lead_conditions":g.get("conditions",{}).get(g.get("proposed")),
                    "semantic_status":shadow.get("status"),"semantic_request_round":shadow.get("request_round"),
                    "semantic_verdict":shadow.get("comparative_verdict"),
                    "semantic_stop_reasons":sem.get("reasons",[]),
                    "review_attempt_count":len(e.get("review_attempts",[])),
                    "event_keys":sorted(e.keys()),"gate_keys":sorted(g.keys()),
                    "semantic_stop_keys":sorted(sem.keys())})
            row={"case":case,"arm":arm,"status":result["status"],"requests":requests,"evaluations":evaluations}
            rows.append(row)
            print(json.dumps({"round16_review_audit":row},sort_keys=True),flush=True)
    assert len(rows)==6
    summary={"reviews":len(rows),"incomplete_by_kind":dict(Counter(r["kind"] for a in rows for r in a["requests"] if r["finish_reason"]=="length")),"new_model_requests":0}
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps({"summary":summary,"rows":rows},sort_keys=True,indent=2))
    print(json.dumps({"round16_review_summary":summary},sort_keys=True))
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--runs",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    main(a.runs,a.out)
