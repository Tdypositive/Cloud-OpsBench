"""Rehearse rationale-only v3 and measure separate shadow proposals on fixed histories."""
from contextlib import redirect_stdout,nullcontext
from collections import Counter
from io import StringIO
from functools import partial
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
import json

from replay99 import fixture,play,v3,stage,engine,REPO,trajectory,need,registry,canonical,run,tag
from survey101 import encode,sha
import cdea_gap_decision as policy
from cdea_state_summary import visible

BASE = REPO/"research/rca_evidence"


def pair(ref,rec,folder):
    shadow = []
    old = policy.rationale
    decide = v3.advance
    slots = []
    gaps = policy.GapHistory()

    def monitor(acc,history,**kw):
        msg = decide(acc,history,**kw)
        if not history:
            slots.append([])
            return msg
        last = acc.records[-1]
        gaps.follow(acc.ledger,last)
        candidates = []
        if (history[-1].action_type=="tool" and last["reason"] not in ("conflict","unresolved_tie","reuse")
                and acc.ledger.entries[-1]["step"]==history[-1].step_id):
            for kind,wire in [("early",policy.earlier_check(acc.ledger,acc.registry)),
                              ("order",policy.impact_first(acc.ledger,last))]:
                if wire:
                    candidates.append((kind,wire))
        slots.append(candidates)
        return msg

    def capture(ledger,history,advice,prompt,fmt):
        note = old(ledger,history,advice,prompt,fmt)
        accepted = [(kind,w) for kind,w in slots[-1] if visible(ledger,history,prompt,{w["basis"]},fmt)]
        shadow.append((note,accepted))
        return note

    _,info,a = play(rec,folder/"a")
    with patch.object(v3,"advance",monitor),patch.object(policy,"rationale",capture),patch.object(
            fixture,"execute",partial(fixture.execute,decision_gap=True)):
        _,trial,b = play(rec,folder/"b")
    need(info==trial and len(a)==len(b)==len(shadow)==len(slots),"Changed execution")
    for f in ["advice.json","ledger.json"]:
        need(fixture.read(folder/"a"/f)==fixture.read(folder/"b"/f),"Changed v3 state")
    advice = fixture.read(folder/"a"/"advice.json")
    reg = registry(rec[1])
    ns = fixture.read(rec[0])["metadata"]["namespace"]
    rows,probes,seen=[],[],set()
    for i,(s,t,prior,(text,alts)) in enumerate(zip(a,b,ref["rows"],shadow,strict=True),1):
        need(sha(s["prompt"])==prior["a"] and policy.MARK not in s["prompt"],"Incorrect v3 baseline")
        need(t["prompt"]==s["prompt"].removesuffix(fixture.REMINDER)+text+fixture.REMINDER
             and fixture.signature(s)==fixture.signature(t) and s["raw_model_output"]==t["raw_model_output"],
             "Rationale changed a frozen action or unrelated prompt content")
        if text:
            packet=advice[i-2]["packet"]
            fixture.check_source(b,t,packet["refs"])
            rows.append(dict(request=i,refs=packet["refs"],goal=packet["goals"][0],chars=len(text),
                             a=prior["a"],b=sha(t["prompt"])))
        if not ref["exact"]:
            continue
        for kind,wire in alts:
            key=canonical(wire["tool"],wire["arguments"],reg,ns)
            need(key is not None,"Invalid alternative")
            if (kind,key) in seen:
                continue
            seen.add((kind,key))
            before=trajectory(a[:i-1])
            after=trajectory(a[i-1:])
            need(all(canonical(x["action_name"],x["action_input"],reg,ns)!=key for x in before),"Repeated")
            with fixture.metadata_canary(REPO/"benchmark/boutique"/rec[1][0]/rec[1][1]) as guard:
                probe=run(key,reg,i)
                current=(advice[i-2].get("packet") or {}).get("check")
                normal=canonical(current["tool"],current["arguments"],reg,ns) if current else None
                baseline=run(normal,reg,i) if normal else None
            need(guard["label_read_attempts"]==0,"Probe isolation")
            later=next((x["step_id"] for x in after if canonical(x["action_name"],x["action_input"],reg,ns)==key),None)
            probes.append((dict(request=i,kind=kind,action=tag(key),later=later,
                                normal=advice[i-2]["reason"]),before,after,probe,baseline))
    changes=Counter(new for _,_,old,new in gaps.transitions if old is not None)
    return rows,probes,dict(changes)


def measure(case,probes):
    from evaluation import load_process_annotation,agent_trajectory,evaluate_trajectory
    if not probes:
        return []
    ann=load_process_annotation(REPO/"process-label/boutique"/case[0],case[1])
    def auto(seq):
        result=evaluate_trajectory(ann,agent_trajectory(dict(steps=seq)))
        return set(result.established_ids)-set(result.manual_review_milestones)
    results=[]
    for event,before,after,probe,baseline in probes:
        row=dict(event,valid=not probe["error"])
        if not probe["error"]:
            alternative=auto(before+[probe])
            original=auto(before+after[:1])
            if baseline and not baseline["error"]:
                default=auto(before+[baseline])
                row.update(vs_offer_extra=len(alternative-default),vs_offer_lost=len(default-alternative))
            row.update(gain=len(alternative-auto(before)),novel=len(alternative-auto(before+after)),
                       equal_tools=bool(after),extra=len(alternative-original),lost=len(original-alternative))
        results.append(row)
    return results


def main():
    expected=fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"]
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        root=Path(tmp)
        _,records=stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            data=[pair(ref,rec,root/str(ref["trace"])) for ref,rec in zip(expected,records,strict=True)]
    # Snapshot latency varies. Bind every action, receipt, error and both request hashes.
    def stable(item):
        notes, probes, changes = item
        return (notes, [(event, list(map(fixture.signature, before)), list(map(fixture.signature, after)),
                         fixture.signature(probe), fixture.signature(baseline) if baseline else None)
                        for event,before,after,probe,baseline in probes], changes)
    frozen=sha(encode(list(map(stable,data))))
    rows=[]
    for rec,ref,(notes,probes,changes) in zip(records,expected,data,strict=True):
        rows.append(dict(trace=ref["trace"],group=ref["group"],notes=notes,changes=changes,probes=measure(rec[1],probes)))
    need(len(rows)==139 and sum(len(x["rows"]) for x in expected)==909,"Cohort drift")
    return dict(frozen=frozen,rows=rows)


if __name__=="__main__":
    print(encode(main()))
