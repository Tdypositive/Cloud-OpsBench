"""Compare exact historical review replies and prompt projections offline.

The original replies and receipts are never modified. No new diagnosis,
provider request, tool execution, acceptance decision or official score.
"""
import argparse
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def load_current(current,name):
    path=current/"research/rca_evidence/runtime"/(name+".py")
    spec=importlib.util.spec_from_file_location("current_"+name,path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def main(frozen,current,runs,structural,out):
    sys.path.insert(0,str(frozen/"research/rca_evidence/runtime"))
    sys.path.insert(0,str(frozen/"agents/cloudops_skill_agent"))
    from code_semantic_review import validate_response
    from runtime.core import StepRecord
    from harness.context import ContextBuilder
    normalize=load_current(current,"semantic_response_normalization").normalize_code_response
    project=load_current(current,"native_context_projection").project_reuse_history
    reviews=[]
    projections=[]
    for row in read(structural)["rows"]:
        case,arm=row["case"],row["arm"]
        path=runs/case/arm
        journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
        for req in journal:
            if req.get("request_kind")!="performance_semantic_shadow" or req.get("finish_reason")!="stop":
                continue
            packet=json.loads(req["prompt"].rsplit("\n",1)[1])
            if packet.get("schema")!="code_comparison_v2":
                continue
            assert req["packet_id"]==packet["packet_id"]
            assert sha256(req["prompt"].encode()).hexdigest()==req["prompt_sha256"]
            try:
                response=json.loads(req["text"])
            except (ValueError,TypeError):
                response=None
            original=json.dumps(response,sort_keys=True)
            before=validate_response(packet,response)
            after=normalize(packet,response)
            assert json.dumps(response,sort_keys=True)==original
            if before is not None:
                assert after is not None and all(after[k]==v for k,v in before.items())
            if after is not None:
                assert after["native_acceptance_authorized"] is False
            rationale=response.get("rationale") if isinstance(response,dict) else None
            result={"case":case,"arm":arm,"request_round":req["round"],
                    "rationale_type":type(rationale).__name__,
                    "rationale_chars":len(rationale.strip()) if isinstance(rationale,str) else None,
                    "historical_valid":before is not None,"normalized_valid":after is not None,
                    "normalization_edits":after.get("normalization_edits",[]) if after else [],
                    "terminal_draft_correct":row["terminal"].get("draft_correct"),
                    "scope":"response_structure_only_not_acceptance_or_causal_truth"}
            reviews.append(result)
            print(json.dumps({"eleventh_normalization_replay":result},sort_keys=True))
        if arm not in {"native_cdea","native_cdea_asrs"}:
            continue
        trace=read(path/"trace.json")
        ledger=read(path/"ledger.json")
        observed=read(path/"observations.json")
        raw_by_ref={r["step"]:r["observation"] for r in observed}
        assert len(raw_by_ref)==len(ledger)
        for e in ledger:
            raw=raw_by_ref[e["step"]]
            if e["status"]=="observed":
                assert isinstance(raw,str) and sha256(raw.encode()).hexdigest()==e["observation_sha256"]
        steps=[StepRecord(**s) for s in trace["steps"]]
        sums={"diagnostic_requests":0,"modified_requests":0,"projected_reuse_occurrences":0,
              "omitted_older_model_thought_occurrences":0,"original_prompt_chars":0,
              "projected_prompt_chars":0,"removed_chars":0,"unmatched_history_requests":0}
        for i,step in enumerate(steps):
            prompt=step.prompt
            marker="## Recorded CDEA automatic observations\n"
            auto=json.loads(prompt.rsplit(marker,1)[1]) if marker in prompt else []
            visible_auto={r["ref"] for r in auto}
            prior=steps[:i]
            available=[e for e in ledger if 0<e["step"]<step.step_id or e["step"] in visible_auto]
            local=SimpleNamespace(entries=available,raw=raw_by_ref.__getitem__)
            projected,changes=project(prior,local)
            sums["diagnostic_requests"]+=1
            sums["original_prompt_chars"]+=len(prompt)
            new=prompt
            if changes:
                by_step={s.step_id:s for s in projected}
                for old in prior:
                    if old.step_id not in {c["step"] for c in changes}:
                        continue
                    before=ContextBuilder._format_step(old)
                    after=ContextBuilder._format_step(by_step[old.step_id])
                    if new.count(before)!=1:
                        new=prompt
                        sums["unmatched_history_requests"]+=1
                        break
                    new=new.replace(before,after,1)
                else:
                    sums["modified_requests"]+=1
                    sums["projected_reuse_occurrences"]+=len(changes)
                    sums["omitted_older_model_thought_occurrences"]+=sum(c["older_model_thought_omitted"] for c in changes)
            sums["projected_prompt_chars"]+=len(new)
            sums["removed_chars"]+=len(prompt)-len(new)
        item={"case":case,"arm":arm,**sums,"scope":"fixed_archive_character_projection_not_live_token_savings"}
        projections.append(item)
        print(json.dumps({"eleventh_context_projection_replay":item},sort_keys=True))
    summary={"original_invalid_code_reviews":sum(not r["historical_valid"] for r in reviews),
             "invalid_now_structurally_valid":sum(not r["historical_valid"] and r["normalized_valid"] for r in reviews),
             "projected_requests":sum(r["modified_requests"] for r in projections),
             "removed_prompt_chars":sum(r["removed_chars"] for r in projections),
             "unmatched_history_requests":sum(r["unmatched_history_requests"] for r in projections),
             "new_model_requests":0,"historical_score_changed":False,
             "semantic_correctness_established":False,"new_acceptance_established":False}
    print(json.dumps({"eleventh_repair_replay_summary":summary},sort_keys=True))
    out.write_text(json.dumps({"summary":summary,"reviews":reviews,"projections":projections},indent=2,sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("frozen","current","runs","structural","out"):
        p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.current.resolve(),a.runs.resolve(),a.structural.resolve(),a.out.resolve())
