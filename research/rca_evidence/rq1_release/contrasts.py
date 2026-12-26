"""Paired top1 JRA gains. Equal N is not necessarily the same set of cases."""
from fractions import Fraction
from runtime_contract import ROLES,need
PAIRS=(("KC-parent","A0"),("KC-parent","K0"),("K0","A0"))
def contrasts(blocks):
    need(isinstance(blocks,(list,tuple)),"ordered planned blocks")
    cases=set()
    for bid,grades in blocks:
        need(type(bid)is str and bid and bid not in cases and set(grades)==set(ROLES) and
             all(v is None or type(v) in (int,float) and v in (0,1) for v in grades.values()),"invalid block/score")
        cases.add(bid)
    def on(rows,a,b):
        n=len(rows);wins=sum(g[a]>g[b] for _,g in rows);loss=sum(g[a]<g[b] for _,g in rows)
        return {"n":n,"gains":wins,"losses":loss,"delta":(wins-loss)/n if n else None}
    complete=[(k,g) for k,g in blocks if all(g[r] is not None for r in ROLES)]
    shared={a+" minus "+b:on(complete,a,b) for a,b in PAIRS}
    pair={a+" minus "+b:on([(k,g) for k,g in blocks if g[a] is not None and g[b] is not None],a,b) for a,b in PAIRS}
    if complete:
        net=lambda x:x["gains"]-x["losses"]
        v=list(shared.values());need(net(v[0])==net(v[1])+net(v[2]),"inconsistent common triple")
    return {"planned_blocks":len(blocks),"planned_diagnoses":3*len(blocks),"complete_triples":len(complete),"pair_specific":pair,"common_triples":shared,
            "correct_of_planned":{r:{"correct":sum(g[r]==1 for _,g in blocks),"planned":len(blocks),"scored":sum(g[r] is not None for _,g in blocks)} for r in ROLES}}
