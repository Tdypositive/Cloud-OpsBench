"""CDEA-03.5.1/2. Offline action provenance and historical next-read audit."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout, nullcontext
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import sys

import block_models88  # noqa: F401
import tiktoken
import inheritance109 as base
from inheritance109 import BASE, REPO, engine, fixture, stage, encode, sha, need, v3
from archive_review_pairs import journal
from inventory97 import GROUPS
from replay98 import registry
from generalization_audit import audit
from cdea_supplement import canonical, Supplements
from cdea_actions import select_check
from cdea_priority import direct_pool
from cdea_candidate_sets import usable_refs
from cdea_node_probe import opportunity
from semantic_fact_proposals import parse_protocol
from intent114 import matches, source, typed_calls, TARGETS
from cdea_gap_guidance import MARKER
from ledger import restore

ARMS=("v3","direct")


def inventory():
    groups={("cdea_"+n if n!="cdea" else n):g for g,names in GROUPS.items() for n in names.split()}
    groups.update(cdea_inheritance="common",cdea_priority="common",cdea_lifecycle="common",
                  cdea_state_summary="mixed",cdea_gap_decision="mixed",cdea_supplement="mixed")
    files={p.stem for p in (BASE/"runtime").rglob("cdea*.py")}
    need(files==groups.keys(),"Unreviewed module")
    scan=audit(roots=("cdea_integrated","cdea_supplement","cdea_lifecycle","cdea_quiet_placement"))
    return dict(groups=groups,counts=Counter(groups.values()),static_modules=scan["scanned_modules"],
                static_findings=scan["findings"])


def capture(acc):
    ledger,reg=acc.ledger,acc.registry
    frame=ledger.priority_audit.frame
    record=acc.records[-1]
    def key(w):
        return canonical(w["tool"],w["arguments"],reg,ledger.namespace)
    main=[(key(r["check"]),sorted(r["goals"])) for r in frame["pool"]]
    valid=usable_refs(ledger)
    prior={key(dict(tool=e["tool"],arguments=e["args"])) for e in ledger.entries}
    def admitted(w):
        k=key(w)
        if k and k not in prior and w["basis"] in valid and select_check([w],ledger,reg)[0]==w:
            return k
    pool=direct_pool(ledger.gap_history.snapshot(),admitted,prior)
    direct=[]
    for item in pool["rows"]:
        validators=set()
        for w,t in zip(item["checks"],item["targets"],strict=True):
            hits=[]
            for c,info in ledger.evaluated:
                if c.identity!=t["candidate"] or tuple(info.get("competition_scope_key") or ())!=tuple(t["scope"]):
                    continue
                for raw in info.get("next_checks") or ():
                    if raw==w or (raw.get("cdea_read_capability") and
                            {k:v for k,v in raw.items() if k!="cdea_read_capability"}==w):
                        suffix="" if raw==w else "_capability_removed"
                        hits.append(info.get("validator","unnamed")+suffix)
            validators.update(hits or ["unmatched"])
        direct.append((item["key"],sorted(validators)))
    show=None
    if record["reason"]=="offer":
        pkt=record["packet"]
        show=(key(pkt["check"]),sorted(pkt["goals"]))
    old=opportunity(ledger,reg)
    node=key(old["wire"]) if old else None
    return dict(main=main,direct=direct,offer=show,node=node,reason=record["reason"],
                node_in_main=bool(node and any(k==node for k,g in main)))


def collect(rec,ref,path,tok,rt):
    saved={}
    original=base.inspect_position
    def watch(acc,last):
        pos=original(acc,last)
        if pos.get("planned"):
            saved[id(pos)]=dict(i=last.step_id,**capture(acc))
        return pos
    # Trace the actual guidance and supplement entrypoints, not offline scoring.
    modules=set()
    def mark(f,event,arg):
        if event=="call":
            n=f.f_globals.get("__name__","")
            if n.startswith("cdea") and f.f_code.co_name!="<module>":
                modules.add(n)
    def traced(fn):
        def call(*args,**kwargs):
            prev=sys.getprofile()
            try:
                sys.setprofile(mark)
                return fn(*args,**kwargs)
            finally:
                sys.setprofile(prev)
        return call
    with patch.object(base,"inspect_position",watch),patch.object(v3,"advance",traced(v3.advance)), \
            patch.object(Supplements,"plan",traced(Supplements.plan)):
        s,panels=base.collect(rec,ref,path,tok,rt)
    if s.strict:
        s.path=path
        s.modules=sorted(modules)
        s.panels={arm:[saved[id(p)] for p in panels[arm] if p.get("planned")] for arm in ARMS}
        s.rec=rec
    return s,panels


def kind(key):
    tool,args=key
    resource=json.loads(args).get("resource_type")
    return tool+("_"+resource if resource else "")


def native_history(s,reg):
    path,_,n,*_=s.rec
    original=fixture.read(path)
    saved=original["steps"][:n]
    calls=journal(path.with_name("model.jsonl"))[:n]
    need(len(calls)==len(saved)==n and all(c["text"]==r["raw_model_output"]
         for c,r in zip(calls,saved,strict=True)),"Unbound historical output")
    result=path.with_name("result.json")
    attrs=fixture.read(result) if result.exists() else {}
    arm=source(attrs)
    # Secondary evidence of intervention, not sufficient to certify a baseline.
    evidence=path.with_name("advice.json")
    s.advice="missing" if not evidence.exists() else ("nonempty" if fixture.read(evidence) else "empty")
    s.request_types=sorted(set(str(c.get("request_kind","absent")) for c in calls))
    s.flags=sorted(k for k,v in attrs.items() if isinstance(v,bool) and v and
                   k in ("enable_advisor","advisor_enabled","enable_cdea","enable_asrs","cdea","asrs","use_advisor"))
    from runtime.core import OutputParser
    parser=OutputParser()
    tools=[]
    counts=Counter()
    raw_by_index={}
    ns=original["metadata"]["namespace"]
    text=[]
    for j,(r,c) in enumerate(zip(saved,calls,strict=True)):
        thought=parser.parse(c["text"]).get("thought") or ""
        text.append(thought)
        counts["responses"]+=1
        counts["has_prompt_hash"]+=int(bool(c.get("prompt_sha256")))
        counts["saved_prompt"]+=int(bool(r.get("prompt")))
        counts["inline_tool_json"]+=int(bool(typed_calls(thought,reg)))
        counts["hash_match"]+=int(bool(r.get("prompt")) and sha(r["prompt"])==c.get("prompt_sha256"))
        if r["action_type"]!="tool":
            continue
        counts.update(native=1,explanation=int(bool(thought.strip())),
                      fact_protocol=int(parse_protocol(thought)[0]=="submitted"))
        key=canonical(r["action_name"],r["action_input"],reg,ns)
        counts["unmapped"]+=int(not key)
        tools.append((j,r,key))
        raw_by_index[j]=key
    # Replays can remove internal steps. Bind by tool ordinal AND exact model output.
    for a in ARMS:
        replay=fixture.read(s.path/a/"trace.json")["steps"]
        native=[r for r in replay if r["action_type"]=="tool"]
        if a=="v3" and len(replay)==n and all(x["raw_model_output"]==y["raw_model_output"]
                for x,y in zip(replay,saved,strict=True)):
            counts["aligned_requests"]=n
            for x,c in zip(replay,calls,strict=True):
                plain=x["prompt"].removesuffix(fixture.REMINDER).split(MARKER)[0]
                counts["native_prompt_match"]+=int(c.get("prompt_sha256") in
                    (sha(plain),sha(plain+fixture.REMINDER)))
        need(len(native)==len(tools) and all(x["raw_model_output"]==y["raw_model_output"]
             for x,(_,y,_) in zip(native,tools,strict=True)),"Tool order drift")
    return arm,ns,tools,counts,text,raw_by_index


def metrics(target,j,text,executed):
    # j is the model response that chose the parent tool, before its result.
    before=matches(text[:j+1],target)
    after=matches(text[j+1:j+2],target)
    later=[n for n,k in executed.items() if n>j and k==target]
    until=min(later,default=len(text)-1)
    candidates=[t for n,t in enumerate(text[:until]) if executed.get(n)!=target]
    # Later explanations cannot justify the original decision. Exclude the draft.
    named=any(json.loads(target[1]).get(x) for x in TARGETS)
    return dict(total=1,named=int(named),prior_topic=int("topic" in before),prior_object=int("object_word" in before),
                prior_scoped=int("scoped" in before),prior_named_tool=int("tool_named" in before),
                prior_events=int("node_events" in before),prior_zero=int("zero_arg" in before),
                later=int(bool(later)),immediate=int(j+1 in later),
                next_topic=int("topic" in after),next_scoped=int("scoped" in after),
                pre_choice_scoped=int("scoped" in matches(candidates,target)))


def grade(s,detail):
    from evaluation import load_process_annotation, agent_trajectory, evaluate_trajectory
    reg=registry(s.case)
    arm,ns,tools,counts,text,executed=native_history(s,reg)
    detail["advice"][s.advice]+=1
    detail["request_types"]["+".join(s.request_types)]+=1
    detail["flags"]["+".join(s.flags) or "none"]+=1
    annotations=load_process_annotation(REPO/"process-label/boutique"/s.case[0],s.case[1])
    def established(prefix):
        result=evaluate_trajectory(annotations,agent_trajectory(dict(steps=prefix)))
        return set(result.established_ids)-set(result.manual_review_milestones)
    prefix=[]
    seen=set()
    prior=set()
    row=dict(trace=s.trace,source=arm,advice=s.advice,original_path=s.rec[0].parent.name=="original")
    hist=defaultdict(Counter)
    for a in ARMS:
        steps=fixture.read(s.path/a/"trace.json")["steps"]
        order={r["step_id"]:n for n,r in enumerate(x for x in steps if x["action_type"]=="tool")}
        by={order[p["i"]]:p for p in s.panels[a]}
        counts[a+"_positions"]=len(by)
        extra={}
        if a=="direct":
            for ev in fixture.read(s.path/a/"supplement.json"):
                if ev["charged"]:
                    k=canonical(ev["tool"],ev["arguments"],reg,ns)
                    extra[order[ev["native"]]]=(k,bool(ev.get("resolved")))
        for n,(j,r,k) in enumerate(tools):
            p=by.get(n)
            if a=="v3":
                prefix.append(dict(r,step_id=n+1))
                now=established(prefix)
                gain=bool(now-seen)
                seen.update(now)
                previous=by.get(n-1)
                if n and k and k not in prior:
                    universe=[] if not previous else [x for x,_ in previous["main"]+previous["direct"]]
                    if previous and previous["offer"]:
                        universe.append(previous["offer"][0])
                    tag="covered" if k in universe else ("outside" if previous else "no_plan")
                    hints=matches(text[:j],k)
                    counts.update({tag:1,tag+"_gain":int(gain),tag+"_topic":int("topic" in hints),
                                   tag+"_scoped":int("scoped" in hints),
                                   tag+"_scoped_gain":int(gain and "scoped" in hints),
                                   tag+"_explicit_gain":int(gain and "tool_named" in hints)})
                    if gain:
                        named=any(json.loads(k[1]).get(x) for x in TARGETS)
                        counts[tag+"_named_gain"]+=int(named)
                        counts[tag+"_topic_gain"]+=int("topic" in hints)
                        counts[tag+"_object_gain"]+=int("object_word" in hints)
                        counts[tag+"_zero_gain"]+=int("zero_arg" in hints)
                        if "scoped" in hints:
                            detail[tag+"_scoped_gain"][kind(k)]+=1
                        detail[tag+"_gain"][kind(k)]+=1
                else:
                    counts.update(other=1,other_gain=int(gain))
                prior.add(k)
            if not p:
                need(n not in extra,"Missing action position")
                continue
            for channel in ("main","direct"):
                for check,goals in p[channel]:
                    detail[a+"_"+channel]["+".join(goals)]+=1
                    counts[a+"_"+channel]+=1
            targets={}
            if p["offer"]:
                target,goals=p["offer"]
                need(target,"Unbound proposal")
                via="pool" if target in [x for x,_ in p["main"]] else "extension"
                detail[a+"_offer_"+via]["+".join(goals)]+=1
                targets[a+"_offer"]=target
            if a=="direct" and p["node"] and p["node_in_main"]:
                targets["node"]=p["node"]
                detail["node_decision"][p["reason"]]+=1
            if n in extra:
                key,resolved=extra[n]
                producers=[v for x,v in p["direct"] if x==key]
                need(len(producers)==1,"Supplement provenance missing")
                targets["extra"]=key
                if resolved:
                    targets["resolved"]=key
                detail["extra_sources"]["+".join(producers[0])]+=1
                counts["extra_resolved"]+=int(resolved)
            for channel,target in targets.items():
                hist[channel].update(metrics(target,j,text,executed))
                detail[channel+"_tools"][kind(target)]+=1
    row["counts"]=+counts
    row["events"]={k:+v for k,v in hist.items()}
    return row


def report(strict):
    previous={r["trace"]:r for r in fixture.read(BASE/"experiments/results/NODE_PREFIX113.json")["rows"]}
    details=defaultdict(Counter)
    rows=[]
    for s in strict:
        row=grade(s,details)
        ref=previous[s.trace]
        row.update(historical_signal=ref["historical_signal"],draft=ref["draft"])
        need(row["events"].get("node",{}).get("total",0)==ref["direct"].get("old",0),
             "Node panel drift")
        rows.append(row)
    def summarize(subset):
        total=Counter()
        events=defaultdict(Counter)
        cases=set()
        for s,r in subset:
            cases.add(tuple(s.case))
            total.update(r["counts"])
            for k,v in r["events"].items():
                events[k].update(v)
        return dict(n=len(subset),cases=len(cases),counts=total,events=events)
    pairs=list(zip(strict,rows,strict=True))
    full=summarize(pairs)
    need(full["n"]==136 and full["cases"]==95 and full["counts"]["native"]==620 and
         all(full["counts"][a+"_positions"]==569 for a in ARMS),"Changed cohort")
    by={name:summarize([(s,r) for s,r in pairs if r["source"]==name]) for name in sorted({r["source"] for r in rows})}
    return dict(by_advice={a:summarize([(s,r) for s,r in pairs if s.advice==a])
                            for a in sorted({s.advice for s in strict})},full=full,by_source=by,original_path=summarize([(s,r) for s,r in pairs if r["original_path"]]),
                signal=summarize([(s,r) for s,r in pairs if r["historical_signal"]]),details=details,
                module_traces=Counter(m for s in strict for m in s.modules),rows=rows)


def main():
    inv=inventory()
    tok=tiktoken.get_encoding("cl100k_base")
    refs=fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"]
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        root=Path(tmp)
        _,records=stage(root)
        restore(root,include=lambda p:p.name=="advice.json")
        with engine(REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            data=[collect(rec,ref,root/str(ref["trace"]),tok,rt) for rec,ref in zip(records,refs,strict=True)]
        strict=[s for s,_ in data if s.strict]
        def freeze():
            return sha(encode([(s.trace,s.panels) for s in strict]))
        plans=freeze()
        need(encode(base.report(data))==encode(fixture.read(BASE/"experiments/results/INHERITANCE109.json")),"Historical drift")
        result=report(strict)
        need(plans==freeze(),"Panel altered")
    print(encode(dict(inventory=inv,plans=plans,**result)))


if __name__=="__main__":
    main()
