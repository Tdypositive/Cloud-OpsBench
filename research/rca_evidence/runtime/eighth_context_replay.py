"""Measure lossless projection on the *actual* archived diagnostic prompts.

Fixed-trajectory counterfactual, no new model calls, no token estimate,
no prediction or scoring changes. Only byte-identical repeat observations
with identical request scope are replaced, using the production projector.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

from native_context_projection import project_history


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def replay(frozen,runs):
    sys.path.insert(0,str(frozen/"agents/cloudops_skill_agent"))
    from runtime.core import StepRecord
    from harness.context import ContextBuilder

    def render(history):
        return "\n\n".join(["## Previous Steps"]+[ContextBuilder._format_step(s) for s in history]) if history else "## Previous Steps\nNone yet."

    plan=read(runs/"plan.json")
    rows=[]
    for item in plan["assignments"]:
        case=item["case"]
        for arm in ("native_cdea","native_cdea_asrs"):
            path=runs/case/arm
            trace=read(path/"trace.json")
            steps=[StepRecord(**s) for s in trace["steps"]]
            journal=[json.loads(l) for l in (path/"model.jsonl").read_text().splitlines() if l.strip()]
            prompt_receipts=Counter(r["prompt_sha256"] for r in journal)
            total,projected_total,references,max_before,max_after=0,0,0,0,0
            changed_requests=0
            for index,step in enumerate(steps):
                prompt=step.prompt
                digest=sha256(prompt.encode()).hexdigest()
                if prompt_receipts[digest]<=0:
                    raise ValueError("Native trace prompt not matched by original model journal")
                prompt_receipts[digest]-=1
                history=steps[:index]
                before=render(history)
                projected,refs=project_history(history)
                after=render(projected)
                if prompt.count(before)!=1:
                    raise ValueError("Original history cannot be uniquely reproduced")
                new=prompt.replace(before,after,1)
                if len(prompt)-len(new)!=sum(r["removed_chars"] for r in refs):
                    raise ValueError("Projection character accounting mismatch")
                # Original state and every distinct raw receipt are retained.
                for r in refs:
                    source=next(s for s in history if s.step_id==r["source_step"])
                    original=next(s for s in history if s.step_id==r["step"])
                    if source.observation!=original.observation or source.observation not in new:
                        raise ValueError("Original receipt not preserved")
                total+=len(prompt)
                projected_total+=len(new)
                max_before=max(max_before,len(prompt))
                max_after=max(max_after,len(new))
                references+=len(refs)
                changed_requests+=bool(refs)
            rows.append({"case":case,"arm":arm,"diagnostic_requests":len(steps),
                         "before_chars":total,"after_chars":projected_total,
                         "saved_chars":total-projected_total,
                         "max_before_chars":max_before,"max_after_chars":max_after,
                         "projected_references_across_prompts":references,
                         "changed_requests":changed_requests})
    totals={}
    for arm in ("native_cdea","native_cdea_asrs"):
        chosen=[r for r in rows if r["arm"]==arm]
        totals[arm]={k:sum(r[k] for r in chosen) for k in
                    ("diagnostic_requests","before_chars","after_chars","saved_chars","changed_requests")}
    print(json.dumps({"native_context_fixed_trajectory_replay":True,"original_model_calls":sum(r["diagnostic_requests"] for r in rows),
                      "new_model_requests":0,"scope":"characters_not_provider_tokens_or_accuracy","totals":totals}))
    for row in rows:
        print(json.dumps({"context_replay_row":row}))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--frozen",type=Path,required=True)
    p.add_argument("--runs",type=Path,required=True)
    a=p.parse_args()
    replay(a.frozen.resolve(),a.runs.resolve())
