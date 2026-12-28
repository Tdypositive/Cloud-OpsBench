"""Audit completed native factorial run without new provider/tool requests.

Only structural states, counts and token usage are emitted. Never emit
observations, prompts, model responses, tool arguments or secret material.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def code(value):
    # Only controlled structural identifiers may enter the public report.
    return value if isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9_]{1,100}",value) else None


def counted(rows):
    return dict(Counter(v for v in rows if v is not None))


def condition_map(value):
    return {k:code(value.get(k)) for k in "BMLX"} if isinstance(value,dict) else {}


def audit(root, runs, aggregate):
    sys.path.insert(0,str(root/"research/rca_evidence/runtime"))
    sys.path.insert(0,str(root/"agents/cloudops_skill_agent"))
    from native_main_experiment import score, ARMS, arm_path
    from asrs_draft_score import terminal_draft
    from evaluation import prediction_scores, load_ground_truth
    actual=score(root,runs)
    if actual!=read(aggregate/"score.json") or actual["diagnostics"]!=read(aggregate/"report.json"):
        raise ValueError("Archived scores or accounting do not reproduce")
    assert read(runs/"plan.json")==read(aggregate/"plan.json")
    plan=read(runs/"plan.json")
    rows=[]
    for item in plan["assignments"]:
        case=item["case"]
        _,category,name=case.split("/")
        for arm in ARMS:
            path=arm_path(runs,case,arm)
            result=read(path/"result.json")
            trace=read(path/"trace.json")
            journal=[json.loads(line) for line in (path/"model.jsonl").read_text().splitlines() if line.strip()]
            events=read(path/"reviews.json") if (path/"reviews.json").is_file() else []
            ledger=read(path/"ledger.json") if (path/"ledger.json").is_file() else []
            observations=read(path/"observations.json") if (path/"observations.json").is_file() else []
            advice=read(path/"advice.json") if (path/"advice.json").is_file() else []
            row={"case":case,"arm":arm,"status":result["status"],
                 "native_action_counts":counted(code(s.get("action_type")) for s in trace["steps"]),
                 "native_tool_counts":counted(code(s.get("action_name")) for s in trace["steps"] if s.get("action_type")=="tool"),
                 "model_requests":len(journal),"charged_tools":result["tools"],
                 "automatic_reads":sum(e["step"]<0 for e in ledger),
                 "automatic_tool_counts":counted(code(e["tool"]) for e in ledger if e["step"]<0),
                 "automatic_statuses":counted(code(e["status"]) for e in ledger if e["step"]<0),
                 "cdea_decisions":counted(code(a.get("status")) for a in advice),
                 "distinct_ledger_action_count":len({json.dumps([e["tool"],e["args"]],sort_keys=True) for e in ledger}),
                 "repeated_ledger_actions":len(ledger)-len({json.dumps([e["tool"],e["args"]],sort_keys=True) for e in ledger}),
                 "review_events":len(events)}
            sem_rounds={r["round"] for r in journal if r.get("request_kind")=="performance_semantic_shadow"}
            review_rounds={a["model_call"] for e in events for a in e.get("review_attempts",[]) if type(a.get("model_call")) is int}
            assert not sem_rounds&review_rounds
            group={}
            for r in journal:
                typ="semantic" if r["round"] in sem_rounds else "numbered" if r["round"] in review_rounds else "diagnostic"
                g=group.setdefault(typ,{"calls":0,"input_tokens":0,"output_tokens":0,
                                        "prompt_chars":0,"max_prompt_chars":0,
                                        "automatic_observation_section_chars":0})
                g["calls"]+=1
                usage=r.get("usage") or {}
                for target,source in (("input_tokens","prompt_tokens"),("output_tokens","completion_tokens")):
                    n=usage.get(source)
                    if type(n) is not int or n<0:
                        raise ValueError("Incomplete usage in archived request")
                    g[target]+=n
                prompt=r.get("prompt")
                assert isinstance(prompt,str) and hashlib.sha256(prompt.encode()).hexdigest()==r["prompt_sha256"]
                g["prompt_chars"]+=len(prompt)
                g["max_prompt_chars"]=max(g["max_prompt_chars"],len(prompt))
                marker="## Recorded CDEA automatic observations\n"
                if typ=="diagnostic" and marker in prompt:
                    g["automatic_observation_section_chars"]+=len(prompt.rsplit(marker,1)[1])
            row["request_groups"]=group
            row["automatic_observation_chars"]=sum(len(o["observation"]) for o in observations if o["step"]<0)
            row["observation_chars_by_tool"]={}
            for o in observations:
                k=code(o["tool"])
                if k:
                    row["observation_chars_by_tool"][k]=row["observation_chars_by_tool"].get(k,0)+len(o["observation"])
            if events:
                final=events[-1]
                gate=final.get("asrs_decision") or {}
                proposed=gate.get("proposed")
                c=gate.get("conditions",{}).get(proposed,{})
                competition=gate.get("observable_competition") or {}
                plan_now=final.get("runtime_plan") or {}
                gap=plan_now.get("competition_gaps") or {}
                semantic=final.get("performance_semantic_shadow") or {}
                semqual=final.get("semantic_stop_shadow") or {}
                info=next((d for d in final.get("asrs_conditions",[]) if isinstance(d,dict)
                           and d.get("candidate")==proposed),{})
                row["terminal"]={"decision":code(final.get("decision")),
                                 "gate_reason":code(gate.get("reason")),
                                 "terminal_status":code(gate.get("terminal_status")),
                                 "qualification":code(gate.get("qualification")),
                                 "asrs_error":code(final.get("asrs_error")),
                                 "conditions":condition_map(c),
                                 "review_phase":code(final.get("review_phase")),
                                 "review_verdict":code(final.get("verdict")),
                                 "numbered_errors":counted(code(a.get("error")) for a in final.get("review_attempts",[])),
                                 "transition_reasons":counted(code(t.get("reason")) for t in final.get("stop_transitions",[])),
                                 "material_rival_count":len(gate.get("material_rivals") or []),
                                 "conflicting_candidate_count":len(gate.get("conflicting_candidates") or []),
                                 "positive_or_unassessed_read_rival_count":len(competition.get("positive_or_unassessed_read_rivals") or []),
                                 "pending_discriminative_read_count":len(competition.get("pending_discriminative_reads") or []),
                                 "rival_read_states":counted(code(g.get("state")) for g in gap.get("rivals",[])+gap.get("additional_material_candidates",[])),
                                 "semantic_status":code(semantic.get("status")),
                                 "semantic_verdict":code(semantic.get("comparative_verdict")),
                                 "semantic_qualification":code(semqual.get("decision")),
                                 "semantic_reasons":[code(x) for x in semqual.get("reasons",[]) if code(x)],
                                 "native_condition_limits":{k:code(v) for k,v in (info.get("native_condition_limits") or {}).items()},
                                 "strict_followups":sum(len(e.get("strict_followups",[])) for e in events)}
                draft,_=terminal_draft(result,events)
                row["terminal"]["draft_correct"]=prediction_scores([draft],load_ground_truth(root/"process-label/boutique"/category,name))["JRA"]==1 if draft else None
            rows.append(row)
    print(json.dumps({"eighth_native_audit":{"score_reproduced":True,"runs":len(rows),
          "new_model_requests":0,"new_tool_calls":0,"rows":rows}},ensure_ascii=False,sort_keys=True))
    return rows


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--frozen",type=Path,required=True)
    p.add_argument("--runs",type=Path,required=True)
    p.add_argument("--aggregate",type=Path,required=True)
    args=p.parse_args()
    audit(args.frozen.resolve(),args.runs.resolve(),args.aggregate.resolve())


if __name__=="__main__":
    main()
