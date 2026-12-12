"""Post-experiment audit only; never imported by diagnostic runtime."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
import re
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
from semantic_fact_proposals import parse_thought, parse_protocol, MARKER
sys.path.insert(0,str(ROOT/"agents/cloudops_skill_agent"))
from runtime.core import OutputParser
from semantic_fact_state import PROMPT_MARKER


def read(path):
    return json.loads(path.read_text())


def safe_enum(value):
    # Reveal only short enum-like values, not arbitrary model/source text.
    return value if isinstance(value,str) and re.fullmatch(r"[A-Za-z_ -]{1,36}",value) else {"type":type(value).__name__,"length":len(value) if isinstance(value,str) else None}


def main(base):
    runs=base/"runs"
    plan=read(runs/"plan.json")
    score=read(base/"original/score.json")
    metrics={(r["case"],r["arm"]):r["metrics"] for r in score["per_case_metrics"]}
    totals=Counter()
    for assignment in plan["assignments"]:
        case=assignment["case"]
        for arm in assignment["arms"]:
            path=runs/case/arm
            result=read(path/"result.json")
            trace=read(path/"trace.json")
            online=result["online_evidence"]
            frames=online["semantic_shadow"]["frames"]
            journal=[json.loads(s) for s in (path/"model.jsonl").read_text().splitlines() if s.strip()]
            assert len(trace["steps"])==len(frames)==len(journal)
            delivery=[]
            protocol_counts=Counter()
            invalid=[]
            scope_deliveries=[]
            for step,frame,j in zip(trace["steps"],frames,journal,strict=True):
                assert j["prompt_sha256"]==sha256(j["prompt"].encode()).hexdigest()
                response=step.get("raw_model_output") or ""
                parsed=OutputParser().parse(response)
                raw=parsed.get("thought") if parsed["type"]=="tool" else None
                protocol_status,_=parse_protocol(raw)
                if parsed["type"]!="tool": protocol_status="native_unparsed"
                assert frame["protocol_status"]==protocol_status
                assert frame["protocol_requested"]==(PROMPT_MARKER in j["prompt"])
                if frame["protocol_requested"]:
                    protocol_counts[protocol_status]+=1
                if "location_comparison" in j["prompt"]:
                    scope_deliveries.append(step["step_id"])
                if step.get("action_type")=="invalid":
                    error=parsed.get("error") or ""
                    kind=("missing_action_or_input" if error.startswith("Expected exactly one") else
                          "invalid_action_json" if error.startswith("Action Input is not a valid object") else
                          "trailing_text_or_nonobject" if error.startswith("Action Input must be one JSON object") else
                          "other_native_rejection")
                    lines=response.splitlines()
                    invalid.append(dict(step=step["step_id"],kind=kind,parsed=parsed["type"],
                        marker_lines=sum(l.startswith(MARKER) for l in lines),
                        action_lines=sum(bool(re.match(r"^Action:",l,re.I)) for l in lines),
                        input_lines=sum(bool(re.match(r"^Action Input:",l,re.I)) for l in lines),
                        marker_after_action_input=bool(re.search(r"(?ms)^Action Input:.*^Evidence-Proposals:",response)),
                        response_chars=len(response),finish_reason=safe_enum(j.get("finish_reason")),
                        provider_status=safe_enum(j.get("status"))))
                rows=parse_thought(raw)
                if not isinstance(raw,str):
                    raw=""
                delivered=PROMPT_MARKER in j["prompt"]
                totals["prompts"]+=1
                totals["extraction_prompt_delivered"]+=int(delivered)
                totals["structured_rows"]+=len(rows)
                if frame["proposal_block_present"] or rows:
                    delivery.append(dict(step=step["step_id"],delivered=delivered,
                        rows=[{"condition":safe_enum(r.get("condition")),"direction":safe_enum(r.get("direction")),
                               "keys":sorted(k for k in r if k in {"object","mechanism","interpretation","condition","direction","citations"})}
                              for r in rows if isinstance(r,dict)],rejections=frame["rejected"],
                        admitted=len(frame["proposals"])))
            totals.update({"protocol_"+k:v for k,v in protocol_counts.items()})
            totals["invalid_actions"]+=len(invalid)
            totals["scope_comparison_requests"]+=len(scope_deliveries)
            state=online["state"]
            # Validated aggregate projections, not raw logs or source text.
            facts=[{k:f[k] for k in ("target","categories","retransmission","cpu_signal","ref") if k in f}
                   for f in state["F"] if "categories" in f]
            questions=[{k:q[k] for k in ("goal","basis_refs","placement_status","retransmission_scopes","latency_scopes",
                        "node_comparison","distinct_scope_comparison","observability") if k in q}
                        for q in state["comparisons"]]
            # Labels are accessed strictly after collecting the online record.
            _,category,name=case.split("/")
            gt=read(ROOT/"process-label/boutique"/category/name/"milestone.json")["result"]
            out=dict(case=case,metrics=metrics[case,arm],ground_truth={k:gt.get(k) for k in ("root_cause","fault_object")},
                first_prediction=result["predictions"][0] if result["predictions"] else None,
                delivered=sum(PROMPT_MARKER in j["prompt"] for j in journal),requests=len(journal),
                structured_attempts=delivery,protocol_counts=protocol_counts,invalid_actions=invalid,
                scope_comparison_requests=scope_deliveries,observed_facts=facts,questions=questions,
                final_candidate_count=len(state["V"]),
                condition_counts=Counter(k+":"+v for row in state["V"].values() for k,v in row.items()))
            print(json.dumps(out,sort_keys=True,ensure_ascii=True))
    print(json.dumps(dict(protocol_audit_complete=True,counts=totals,provider_requests=0,labels_used_posthoc_only=True)))


if __name__=="__main__":
    main(Path(sys.argv[1]))
