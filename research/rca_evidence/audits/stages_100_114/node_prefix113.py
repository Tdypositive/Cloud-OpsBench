"""CDEA-03.4.1. Offline pre-dispatch census and one isolated SDK delivery per arm."""
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import block_models88  # noqa: F401
import tiktoken
import inheritance109 as base
import linkage112 as prior
import archive_review_pairs as archive
import blind_node_review as blind
import node_event_wire as legacy
import cdea_event_delivery as excerpt
from inheritance109 import REPO, BASE, fixture, stage, engine, need, sha, encode
from discrimination110 import registry, run, step, local, has, replay
from cdea_supplement import Supplements, MARKER, canonical
from cdea_gap_guidance import render
from cdea_node_probe import opportunity, node_history
from asrs_scheduling import CORDON
from node_scope113 import isolated, pick, overlay_steps

ARMS = ("v3","direct")
STOP = "Thought: End of offline delivery check.\nAction: Submit\nAction Input: "+json.dumps(dict(
    key_evidence_summary="Fixture only", top_3_predictions=[
        dict(rank=i,root_cause="fixture",fault_object="fixture") for i in (1,2,3)]))


def node_key(w,reg,ns):
    if not w or w.get("tool")!="DescribeResource":
        return None
    key = canonical(w["tool"],w["arguments"],reg,ns)
    return key if key and json.loads(key[1]).get("resource_type")=="nodes" else None


def screen(acc):
    ledger,reg=acc.ledger,acc.registry
    options=[]
    blocks=[((tuple(info["competition_scope_key"]),c.identity),
             info["captured_placement_predicates"]["blocked"])
            for c,info in ledger.evaluated if info.get("candidate_source")=="observed"
            and info.get("competition_scope_key") and info.get("captured_placement_predicates")]
    for p in prior.inventory(ledger,reg)["plans"]:
        goals=[g for g in p["targets"] if g["kind"]=="node"]
        if not goals:
            continue
        name=json.loads(p["action"][1])["name"]
        matches=isolated(blocks,CORDON,name,[g["target"] for g in goals])
        options.append(dict(key=p["action"],isolated=sorted(matches),goals=goals))
    return dict(options=options,conflict=bool(ledger.state.get("conflicts") or
        ledger.state.get("conflicting_pods") or any("conflict" in c.conditions.values()
        for c,_ in ledger.evaluated)),repeat=ledger.actions[-1]["delta"]["kind"]=="repeat")


def collect(rec,ref,path,tok,rt):
    saved={}
    inspect=base.inspect_position
    def watch(acc,last):
        pos=inspect(acc,last)
        if pos.get("planned"):
            old=opportunity(acc.ledger,acc.registry)
            old=node_key(old["wire"],acc.registry,acc.ledger.namespace) if old else None
            packet=acc.records[-1]["packet"]
            show=node_key((packet or {}).get("check"),acc.registry,acc.ledger.namespace)
            pool=acc.ledger.priority_audit.frame["pool"]
            main=[node_key(v["check"],acc.registry,acc.ledger.namespace) for v in pool]
            saved[id(pos)]=dict(i=last.step_id,old=old,main=[k for k in main if k],
                                show=show,reason=pos["reason"],**screen(acc))
        return pos
    with patch.object(base,"inspect_position",watch):
        s,panels=base.collect(rec,ref,path,tok,rt)
    if s.strict:
        s.ns=fixture.read(rec[0])["metadata"]["namespace"]
        calls=archive.journal(rec[0].with_name("model.jsonl"))[:rec[2]]
        s.rid=calls[-1]["response_id"]
        s.hashes=[c["prompt_sha256"] for c in calls]
        s.path=path
        s.panel={}
        for arm in ARMS:
            occupied={-r["step"] for r in s.arms[arm].obs if r["step"]<0}
            rows=[saved[id(p)] for p in panels[arm] if p.get("planned")]
            for row in rows:
                args={k:row[k] for k in ("options","conflict","repeat")}
                row.update(busy=row["i"] in occupied, unique=pick(**args),
                           free=pick(**args,busy=row["i"] in occupied))
            s.panel[arm]=rows
    return s,panels


def past(root,records,rt,rules):
    """Reproduce the two earlier development cohorts separately from the new policy."""
    a,b,checks={},{},[]
    for i,r in enumerate(records):
        check=blind.gap.replay(root,r,rt,rules)
        checks.append(check)
        status=check["trial"]["status"]
        if status not in ("already_accepted","not_offered"):
            a[r["draft_id"]]=(tuple(r["case"]),status)
        actions=[s["raw_model_output"] for s in fixture.read(root/r["path"])["steps"][:r["n"]]]
        _,events,_,_=legacy.run("boutique/"+"/".join(r["case"]),actions,root/f"prior-{i}",True)
        if events:
            need(len(events)==1,"Duplicate old probe")
            b[r["draft_id"]]=(tuple(r["case"]),events[0])
    need(blind.digest(json.dumps(checks,sort_keys=True))==blind.GAPS,"53 eligibility drift")
    for cohort in (a,b):
        need(len(cohort)==16 and len({k for k,v in cohort.values()})==10,"Historical cohort drift")
    return a,b


def probe(s,arm,tok):
    """Read each distinct snapshot wire once per history, after all selections are sealed."""
    pool={k for p in s.panel[arm] for k in [p["old"],p["show"],*p["main"],
          *[x["key"] for x in p["options"]]] if k}
    reg=registry(s.case)
    results={}
    for k in sorted(pool):
        out=run(k,reg,1)
        text=out["observation"] or ""
        status=node_history(text,out["action_input"]["name"])["status"] if not out["error"] else "unavailable"
        results[k]=dict(status=status,digest=sha(text),tokens=len(tok.encode_ordinary(text)))
    return results


def dependency(s,rt,rules):
    ledger=prior.restore(s,rt,rules)
    reg=registry(s.case)
    obs=s.arms["direct"].obs
    seq=[step(r) for r in obs]
    outcomes=[]
    for p in prior.inventory(ledger,reg)["plans"]:
        targets={g["target"] for g in p["targets"] if g["kind"]=="prerequisite"}
        tool,args=p["action"][0],json.loads(p["action"][1])
        if not targets or tool!="DescribeResource" or args.get("resource_type")!="deployments":
            continue
        templates={r["step"] for r in obs if r["tool"]=="GetAppYAML" and r["status"]=="observed"
                   and r["arguments"].get("app_name")==args["name"]}
        if len(templates)!=1:
            outcomes.append(dict(reason="missing_or_ambiguous_template"))
            continue
        dep=run(p["action"],reg,len(obs)+1)
        need(not dep["error"],"Owner probe failed")
        views={}
        for mode in ("none","yaml","dep","yaml_dep","dep_yaml"):
            view=local(replay(overlay_steps(seq,dep,templates,mode),s,rt,rules))
            views[mode]=sorted((k,axis) for k in targets if k in view
                               for axis in "ML" if has(view[k],axis))
        outcomes.append(dict(reason="paired",views=views))
    return outcomes


def event_block(row):
    view=excerpt.event_view(dict(row,args=row["arguments"],step=row["ref"]),row["observation"])
    need(view and view["spans"],"No bound event section")
    raw=row["observation"]
    section="".join(span["text"] for span in view["spans"])
    offset=len(raw)-len(section)
    need(raw.endswith(section) and section.startswith("Events:"),"Section changed")
    for span in view["spans"]:
        need(span["id"]==f"E{row['ref']}.{offset}","Unbound source id")
        offset+=len(span["text"])
    return excerpt.render([view])


def drop_test(s,p,rt,rules):
    """Remove one earlier supplement at a time. Hold other tool results fixed."""
    prefix=[r for r in s.arms["direct"].obs if abs(r["step"])<=p["i"]]
    reg=registry(s.case)
    def eligible(omit):
        ledger=prior.prev.PlacementLedger(s.ns,rt.component,rules)
        for r in prefix:
            if r["step"]!=omit:
                ledger.append(NS(prompt="",**step(r)))
        plan=opportunity(ledger,reg)
        return bool(plan and node_key(plan["wire"],reg,s.ns)==p["old"])
    need(eligible(None),"Could not restore existing probe")
    dropped=[]
    for r in prefix:
        if r["step"]<0 and not eligible(r["step"]):
            dropped.append(r["tool"]+"_"+r["arguments"].get("resource_type",""))
    return sorted(dropped)


def sdk(s,arm,tok,*,compact=False):
    """Probe at the first free position. An extra receipt ends scripted historical replies."""
    first=next((p for p in s.panel[arm] if p["free"]),None)
    if not first:
        return None
    i,key=first["i"],first["free"]
    old=fixture.read(s.path/arm/"trace.json")["steps"]
    original=Supplements.plan
    advance=base.v3.advance
    sent,drift=[],[]
    folder=s.path/(("compact-" if compact else "probe-")+arm)
    original_render=Supplements.render
    projected=[]
    def deliver(self):
        if not compact or not projected:
            return original_render(self)
        base=NS(receipts=self.receipts[:-1])
        return original_render(base)+event_block(self.receipts[-1])
    def choose(self,acc,last,prompt,fmt):
        normal=original(self,acc,last,prompt,fmt) if arm=="direct" else dict(
            native=last.step_id,request=last.step_id+1,reason="v3_only",charged=False)
        if normal["reason"]=="selected" or last.error or not acc.ledger.entries or (
                acc.ledger.entries[-1]["status"]!="observed" or fmt(last) not in prompt):
            return normal
        choice=pick(**screen(acc))
        if not choice:
            return normal
        if compact:
            plan=opportunity(acc.ledger,acc.registry)
            if not plan or node_key(plan["wire"],acc.registry,acc.ledger.namespace)!=choice:
                return normal
            projected.append(last.step_id)
        return dict(native=last.step_id,request=last.step_id+1,reason="selected",charged=False,
                    tool=choice[0],arguments=json.loads(choice[1]),targets=[])
    def issue(acc,history,**kw):
        text=advance(acc,history,**kw)
        # A recorded check must not also be recommended in this same request.
        if history and history[-1].step_id==i and first["show"]==key:
            return ""
        return text
    def respond(**kw):
        msg=kw["messages"][0]["content"]
        j=len(sent)
        sent.append(msg)
        answer=STOP
        if j<i and msg==old[j]["prompt"]:
            answer=old[j]["raw_model_output"]
        elif j!=i:
            drift.append(j)
        return NS(choices=[NS(message=NS(content=answer),finish_reason="stop")],
                  usage=NS(prompt_tokens=10,completion_tokens=5,
                           model_dump=lambda **kw:dict(prompt_tokens=10,completion_tokens=5)),
                  model="fixture",id=str(j))
    case="boutique/"+"/".join(s.case)
    with fixture.metadata_canary(REPO/"benchmark"/case) as audit, patch.object(
            Supplements,"plan",choose),patch.object(Supplements,"render",deliver),patch.object(base.v3,"advance",issue):
        client=NS(chat=NS(completions=NS(create=fixture.guarded_completion(respond,audit))))
        result=fixture.execute(REPO,case,folder,cdea=True,asrs=False,settings=fixture.SETTINGS,
            model="fixture",temperature=0,qwen=False,sdk=client,evidence_guidance=True,
            address_guidance=True,gap_lifecycle=True,supplemental_checks=True)
    fixture.verify_isolation(audit)
    need(not drift and len(sent)==i+1 and result["status"]=="accept","SDK divergence")
    obs=fixture.read(folder/"observations.json")
    expected=[r for r in s.arms[arm].obs if abs(r["step"])<=i]
    need(obs[:-1]==expected and result["tools"]==len(obs) and obs[-1]["step"]==-i,"Prefix or charge")
    need(node_key(obs[-1],registry(s.case),s.ns)==key and
         obs[-1]["observation_sha256"]==s.results[arm][key]["digest"],"Wrong node or receipt")
    if compact:
        # Preserve all prior receipts, guidance and native observations byte for byte.
        need(projected==[i] and not first["show"],"Unexpected compact intervention")
        event=event_block(dict(obs[-1],ref=-i))
        baseline=old[i]["prompt"]
        need(baseline.endswith(fixture.REMINDER) and sent[-1]==
             baseline.removesuffix(fixture.REMINDER)+event+fixture.REMINDER,"Prompt lost context")
        return len(tok.encode_ordinary(sent[-1]))-len(tok.encode_ordinary(baseline))
    body=sent[-1].split(MARKER)[-1].removesuffix(fixture.REMINDER)
    receipts=json.loads(body)
    need([x["ref"] for x in receipts]==[r["step"] for r in obs if r["step"]<0] and
         receipts[-1]["observation"]==obs[-1]["observation"] and
         "Observation: "+old[i-1]["observation"] in sent[-1],"Missing delivery")
    return dict(step=i,status=s.results[arm][key]["status"],
                tokens=len(tok.encode_ordinary(sent[-1]))-len(tok.encode_ordinary(old[i]["prompt"])))


def grade(s,arm,correct,reference,legacy_sets):
    reg=registry(s.case)
    sdk_result=s.sdk[arm]
    outcomes=s.results[arm]
    positions=s.panel[arm]
    steps=fixture.read(s.path/arm/"trace.json")["steps"]
    advice=fixture.read(s.path/arm/"advice.json")
    reads=s.arms[arm].obs
    tally=Counter(planned=len(positions),native=len([r for r in reads if r["step"]>0]))
    def status(k):
        return outcomes[k]["status"]
    def plus(key):
        return key and status(key)=="toward_disabled"
    def read_key(r):
        return node_key(r,reg,s.ns)
    def later(i,k):
        return [r for r in reads if abs(r["step"])>=i+1 and read_key(r)==k]
    seen,all_keys,unique,older=set(),set(),set(),set()
    for p in positions:
        i=p["i"]
        choices={x["key"] for x in p["options"]}
        all_keys.update(choices)
        tally.update(legal=len(choices),nonempty=int(bool(choices)),multiple=int(len(choices)>1),
                     old=int(bool(p["old"])),main=int(bool(p["main"])),
                     unique=int(bool(p["unique"])),free=int(bool(p["free"])),
                     busy=int(bool(p["unique"] and p["busy"])))
        if p["old"]:
            older.add(p["old"])
        if p["unique"]:
            unique.add(p["unique"])
        if p["show"]:
            k=p["show"]
            seen.add(k)
            need(render(advice[i-1]["packet"]) in steps[i]["prompt"],"Missing SDK suggestion")
            tally.update(shown=1,same_saved_input=int(i<len(s.hashes) and s.hashes[i]==sha(steps[i]["prompt"])),executed_later=int(bool(later(i,k))),
                         immediate=int(any(r["step"]==i+1 for r in later(i,k))))
        if p["unique"] and plus(p["unique"]):
            tally["signal_"+p["reason"]]+=1
            tally.update(hit_position=1,old_same=int(p["unique"]==p["old"]),
                         main_same=int(p["unique"] in p["main"]),shown_same=int(p["unique"]==p["show"]),
                         filter_reuse=int(p["reason"]=="reuse"),
                         submit_next=int(steps[i]["action_type"]=="submit"),
                         native_later=int(bool(later(i,p["unique"]))))
    for r in reads:
        if not read_key(r):
            continue
        j=abs(r["step"])
        raw=r["observation"]
        vis=bool(raw and j<len(steps) and (("Observation: "+raw in steps[j]["prompt"]) if r["step"]>0
            else json.dumps(raw,ensure_ascii=False) in steps[j]["prompt"]))
        sig=node_history(raw,r["arguments"]["name"])["status"]
        tally.update(node_read=1,observed=int(r["status"]=="observed"),delivered=int(vis),
                     read_signal=int(sig=="toward_disabled"),visible_signal=int(vis and sig=="toward_disabled"))
    for name,keys in (("legal",all_keys),("unique",unique),("old",older),("shown",seen)):
        tally.update({name+"_distinct":len(keys),name+"_signal":sum(bool(plus(k)) for k in keys),
                      name+"_tokens":sum(outcomes[k]["tokens"] for k in keys)})
    if arm=="direct" and s.compact:
        tally.update(compact=1,compact_tokens=s.compact["tokens"],
                     compact_signal=int(bool(plus(s.compact["key"]))),
                     compact_submit=int(steps[s.compact["i"]]["action_type"]=="submit"),
                     compact_compare=int(s.compact["compare"]))
        for name in s.compact["lost_without"]:
            tally["lost_without_"+name]+=1
    target=bool(reference["temporal"].get("order"))
    first=next((p for p in positions if p["free"]),None)
    selected=first["free"] if first else None
    signal=bool(plus(selected))
    if sdk_result:
        need(sdk_result["status"]==status(selected),"First check mismatch")
        candidate=next(x["isolated"] for x in first["options"] if x["key"]==selected)
        match=any(correct(name) for scope,name in candidate)
        tally.update(injected=1,sdk_tokens=sdk_result["tokens"],signal=int(signal),
                     signal_match=int(signal and match),signal_other=int(signal and not match),
                     wrong_draft_signal=int(signal and not reference["draft"]),
                     correct_draft_no_signal=int(not signal and reference["draft"]),
                     first_old_same=int(first["old"]==selected),
                     first_shown_same=int(first["show"]==selected),
                     first_next_submit=int(steps[first["i"]]["action_type"]=="submit"),
                     later_duplicate=int(bool(later(first["i"],selected))))
        tally["outcome_"+status(selected)] += 1
    if reads and reads[-1]["step"]<0:
        tally.update(last_extra=1,last_extra_submit=int(steps[abs(reads[-1]["step"])]["action_type"]=="submit"))
    if target:
        tally.update(terminal_order=1,terminal_recovered=int(signal),
                     terminal_no_legal=int(not all_keys),terminal_no_unique=int(not unique),
                     terminal_first_ever=int(any(plus(k) for k in unique)))
    for n,cohort in enumerate(legacy_sets):
        known=s.rid in cohort
        old_case=tuple(s.case) in {c for c,_ in cohort.values()}
        tag=("p53","p57")[n]
        tally.update({tag+"_trace":int(known),tag+"_case":int(old_case),
                      tag+"_signal_trace":int(known and signal),tag+"_signal_case":int(old_case and signal),
                      tag+"_probe_outside":int(bool(selected) and not old_case),
                      tag+"_negative":int(known and cohort[s.rid][1]=="no_pair"),
                      tag+"_negative_read":int(known and cohort[s.rid][1]=="no_pair" and bool(selected))})
    return {k:v for k,v in tally.items() if v}


def report(strict,cohorts):
    from evaluation import load_ground_truth,prediction_scores
    previous={r["trace"]:r for r in fixture.read(BASE/"experiments/results/LINKAGE112.json")["rows"]}
    rows=[]
    dep=Counter()
    for s in strict:
        label=load_ground_truth(REPO/"process-label/boutique"/s.case[0],s.case[1])
        def correct(name):
            cause,sep,obj=name.partition("@")
            return bool(sep and prediction_scores([dict(fault_object=obj,root_cause=cause)],label)["JRA"])
        ref=previous[s.trace]
        row=dict(trace=s.trace,draft=ref["draft"],historical_signal=bool(ref["temporal"].get("order")))
        for arm in ARMS:
            row[arm]=grade(s,arm,correct,ref,cohorts)
        for test in s.dep:
            dep[test["reason"]]+=1
            if test["reason"]!="paired":
                continue
            views=test["views"]
            dep["order_equal"]+=int(views["dep_yaml"]==views["yaml_dep"])
            for mode,result in views.items():
                for axis in "ML":
                    dep[mode+"_"+axis]+=int(any(a==axis and correct(k[1]) for k,a in result))
            both=set(views["dep_yaml"]) & set(views["yaml_dep"])
            requires=both-set(views["dep"])-set(views["yaml"])-set(views["none"])
            row["both_needed"]=any(correct(k[1]) and a=="M" for k,a in requires)
            dep["requires_both"]+=int(row["both_needed"])
        rows.append(row)
    def summarize(arm,slice_rows):
        totals=Counter()
        traces=Counter()
        cases={}
        for s,r in slice_rows:
            totals.update(r[arm])
            traces.update(r[arm].keys())
            for k in r[arm]:
                cases.setdefault(k,set()).add(tuple(s.case))
        return dict(counts=totals,traces=traces,cases={k:len(v) for k,v in cases.items()})
    full=list(zip(strict,rows,strict=True))
    need(len(full)==136 and sum(r["historical_signal"] for r in rows)==13,"Population changed")
    a,b=cohorts
    overview=dict(prior_shared_ids=len(a.keys() & b.keys()),
                  prior_shared_cases=len({c for c,t in a.values()} & {c for c,t in b.values()}),
                  prior_same_status=sum(a[k]==b[k] for k in a.keys() & b.keys()),
                  strict_cases=len({tuple(s.case) for s in strict}),dependencies=dep)
    for arm in ARMS:
        overview[arm]=summarize(arm,full)
        overview[arm+"_target"]=summarize(arm,[(s,r) for s,r in full if r["historical_signal"]])
        need(overview[arm]["counts"]["planned"]==569,"Planning denominator changed")
    return dict(overview=overview,rows=rows)


def main():
    tok=tiktoken.get_encoding("cl100k_base")
    refs=fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"]
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        root=Path(tmp)
        _,records=stage(root)
        previous=archive.collect(root)
        need(len(previous)==61,"Historical sample drift")
        archive.observed_sets(root,previous)
        with engine(REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            rules=rt.component.load_rules()
            data=[collect(rec,ref,root/str(ref["trace"]),tok,rt) for rec,ref in zip(records,refs,strict=True)]
            strict=[s for s,_ in data if s.strict]
            def freeze():
                return sha(encode([(s.trace,s.panel) for s in strict]))
            plans=freeze()
            for s in strict:
                s.terminal=prior.rank.terminal(s,rt,rules)
                with fixture.metadata_canary(REPO/"benchmark/boutique"/s.case[0]/s.case[1]) as guard:
                    s.results={arm:probe(s,arm,tok) for arm in ARMS}
                    s.dep=dependency(s,rt,rules)
                need(not guard["label_read_attempts"],"Evaluation access")
                s.sdk={arm:sdk(s,arm,tok) for arm in ARMS}
                s.compact=None
                first=next((p for p in s.panel["direct"] if p["free"]),None)
                if first and first["free"]==first["old"]:
                    advice=fixture.read(s.path/"direct/advice.json")[first["i"]-1]
                    compare=advice["reason"]=="reuse" and "minimal_relaxations" in advice["packet"]
                    s.compact=dict(key=first["free"],i=first["i"],compare=compare,
                                   lost_without=drop_test(s,first,rt,rules),
                                   tokens=sdk(s,"direct",tok,compact=True))
            need(plans==freeze(),"Plan changed")
            receipts=sha(encode([(s.trace,{arm:sorted(s.results[arm].items()) for arm in ARMS},
                                  s.dep,s.sdk) for s in strict]))
            cohorts=past(root,previous,rt,rules)
        need(encode(base.report(data))==encode(fixture.read(BASE/"experiments/results/INHERITANCE109.json")),"Replay drift")
        output=report(strict,cohorts)
        # This post-hoc projection must reproduce every previously frozen policy result.
        initial=[dict(r,direct={k:v for k,v in r["direct"].items()
                                 if not k.startswith(("compact","lost_without_"))}) for r in output["rows"]]
        need(sha(json.dumps(initial,sort_keys=True,separators=(",",":")))=="58c5ad0d90a72fc451baca28ac2bffa9064135e88b573ca86b9ae892e528c1e4","Full panel drift")
    print(encode(dict(plans=plans,receipts=receipts,**output)))


if __name__=="__main__":
    main()
