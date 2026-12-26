"""Offline only. Run from repo with runtime, audits and accounting on PYTHONPATH.
No remote model. The historical trajectory is never extended with generated replies.
"""
import json
import re
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import cdea_gap_guidance as guidance
from observation_helpers import inventory, decode_log, rows
from prefix_creation import (stage, replay, variants, branch, gap, point, dump, digest, need,
                             BASE, REPO, read, engine, QUOTA_CAUSES, indicators, choose, LIST, anchor)
from prefix_delay import FIRST
from prefix_horizon import tool_steps, score
from gap_guidance80 import run
from shared_output_protocol import REMINDER
from diagnostic_isolation_probe import metadata_canary

ARMS = ('pods','quiet','log')
MARK = "\n\n## Optional workload check\n"
EMPTY = 'No active metric anomalies detected at this time.'


def positive_log(s, status, ns):
    a = s.get('action_input') or {}
    if (not isinstance(s.get('observation'),str) or s.get('error') or status != 'observed' or a.get('namespace', ns) != ns
            or s['action_name'] not in ('GetErrorLogs','GetRecentLogs')):
        return False
    obj = decode_log(s['observation'])
    if isinstance(obj, str):
        obj = decode_log(obj)
    if s['action_name'] == 'GetErrorLogs':
        return (isinstance(obj,dict) and type(obj.get('total_errors')) is int and obj['total_errors'] > 0
                and isinstance(obj.get('patterns'),list)
                and any(isinstance(p,dict) and isinstance(p.get('sample'),str) and p['sample'].strip()
                        and type(p.get('count')) is int and p['count']>0 for p in obj['patterns']))
    if isinstance(obj,list):
        for row in obj:
            r = decode_log(row) if isinstance(row,str) else row
            if isinstance(r,dict) and (r.get('error') or str(r.get('severity','')).lower() in ('error','fatal')):
                return True
    return False


def anchors(steps, hist, at, ns):
    # The first opportunity per arm. Never look past a triggering receipt to choose a wire.
    out = {'pods':at}
    for k,(s,t) in enumerate(zip(steps,hist,strict=True),1):
        if k <= at:
            continue
        if s['action_name']=='GetAlerts':
            if (s.get('error') or t['status']!='observed' or (s.get('observation') or '').strip()!=EMPTY
                    or (s.get('action_input') or {}).get('namespace',ns)!=ns):
                break
            out.setdefault('quiet',k)
        if 'quiet' in out and positive_log(s,t['status'],ns):
            out['log']=k
            break
    return out


def capture(rec, rt, rules):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    calls = {}
    original = gap.read_once
    def observe(ledger, registry, wire):
        raw,e = original(ledger,registry,wire)
        ledger.steps[-1].action_type = 'tool'
        ref = point(e['tool'],e['args'],raw,e['status'],[],registry,ledger.namespace)['receipt']
        need(ref is not None,'Unobserved tool')
        item = dict(action_type='tool',action_name=e['tool'],action_input=e['args'],observation=raw,error=None)
        need(calls.setdefault(ref,item)==item,'Ambiguous receipt')
        return raw,e
    folder=REPO/'benchmark/boutique'/rec[1][0]/rec[1][1]
    with metadata_canary(folder),patch.object(gap,'read_once',observe):
        b = replay(rec,rt,rules)
        v = variants(rec,b,rt,rules)
        first = v.get('inventory',{})
        if not first.get('walk'):
            return b,v,None
        steps=tool_steps(rec)
        ns=read(rec[0])['metadata']['namespace']
        pos=anchors(steps,v['history'],first['at'],ns)
        tools=create_k8s_tools(str(folder),system='boutique',fault_category=rec[1][0])
        reg=build_tool_registry(tools)
        plans={'pods':first}
        for arm,k in pos.items():
            if arm!='pods':
                plans[arm]=branch(steps[:k],ns,rt,rules,tools,reg,'inventory')
        return b,v,(steps,plans,calls)


def signature(step):
    return [step.get(k) for k in ('step_id','action_name','action_input','action_type','observation','error')]


def delivery(rec,active,folder):
    """Check actual offline SDK inputs. Use the same frozen model texts on both sides."""
    steps,plans,calls=active
    p,c,n,*_=rec
    saved=read(p)['steps'][:n]
    replies=[s['raw_model_output'] for s in saved]
    case='boutique/'+'/'.join(c)
    base,advice=run(case,replies,folder/'base')
    need(base['steps'][-1]['action_type']=='submit','Unexpected earlier Submit')
    fn=guidance.advance
    out={}
    for arm,plan in plans.items():
        if not plan['walk']:
            continue
        k=plan['at']
        request=steps[k-1]['step_id']+1
        need(all(signature(a)==signature(b) for a,b in zip(saved[:request-1],base['steps'][:request-1],strict=True)),
             'Different trigger prefix')
        first=calls[plan['walk'][0]['receipt']]
        refs=sorted({steps[plans[x]['at']-1]['step_id'] for x in ARMS[:ARMS.index(arm)+1]})
        blocks=[]
        def inject(acq,history):
            block=fn(acq,history)
            if not history or history[-1].action_type!='tool' or blocks:
                return block
            ledger=acq.ledger
            actual=[vars(step) for step in history if step.action_type=='tool']
            start=next((j for j,(s,e) in enumerate(zip(actual,ledger.entries,strict=True),1)
                        if anchor(s,e['status'],ledger.namespace)=='inventory'),None)
            if start is None:
                return block
            pos=anchors(actual,ledger.entries,start,ledger.namespace)
            if pos.get(arm)!=len(actual):
                return block
            wire,_=choose(ledger,acq.registry,LIST)
            need(wire is not None and wire['tool']==first['action_name'] and wire['arguments']==first['action_input'],
                 'Native and scripted next checks differ')
            basis=sorted({actual[pos[x]-1]['step_id'] for x in ARMS[:ARMS.index(arm)+1]})
            need(basis==refs and not block and len(history)+1==request,'Unexpected trigger')
            msg=MARK+json.dumps(dict(refs=basis,**wire,
                question='Do desired and ready workload counts differ? Listed Pods alone cannot establish coverage. '
                         'Continue a stronger investigation if available. A gap does not establish its cause.'),
                         sort_keys=True,separators=(',',':'))
            blocks.append(msg)
            return msg
        with patch.object(guidance,'advance',inject):
            new,_=run(case,replies,folder/arm)
        msg,=blocks
        for i,(old,changed) in enumerate(zip(base['steps'],new['steps'],strict=True),1):
            orig=old['prompt']
            need(orig.endswith(REMINDER) and MARK not in orig,'Protocol changed')
            target=orig[:-len(REMINDER)]+msg+REMINDER if i==request else orig
            need(changed['prompt']==target and signature(old)==signature(changed),'Nonlocal change')
            if i==request:
                need(all('Observation: '+saved[j-1]['observation'] in orig for j in refs),'Missing basis')
        out[arm]=dict(request=request,requests_checked=len(replies),other_notice=bool(advice[request-2]['packet']))
    return out


def proc(ann,seq):
    s=score(ann,seq)
    need(s.total_tool_calls==len(seq),'Tool steps changed')
    ids={m.milestone_id:i for i,m in enumerate(ann.milestones,1)}
    return dict(mc=s.milestone_coverage,ee=s.evidence_efficiency,ecr=bool(s.process_complete),
                hits={ids[key]:value.step_index+1 for key,value in s.established.items()},
                manual=len(s.manual_review_milestones))


def compare(ann,steps,hist,plan,calls,grade):
    k,walk=plan['at'],plan['walk']
    seq=[calls[t['receipt']] for t in walk]
    def flags(path):
        f=indicators(path,grade)
        f['bml']=any(grade(p)['JRA'] and p['flags'][:3]==['supported']*3 for p in path[-1]['pool'])
        return sorted(key for key,val in f.items() if val)
    result=dict(at=k,stop=plan['stop'],reads=len(walk),before=flags(hist[:k]),windows=[])
    for j in range(1,len(walk)+1):
        path=hist[:k]+walk[:j]
        new=flags(path)
        w=dict(step=k+j,after=new,paired=k+j<=len(hist))
        if w['paired']:
            old=flags(hist[:k+j])
            a=proc(ann,steps[:k+j])
            b=proc(ann,steps[:k]+seq[:j])
            lost=sorted(set(a['hits'])-set(b['hits']))
            gain=sorted(set(b['hits'])-set(a['hits']))
            w.update(original=old,old=a,new=b,lost=lost,gain=gain,
                     displaced=[t['action'] for t in hist[k:k+j]],
                     equal_receipts=[bool(t['receipt'] and t['receipt'] in {r['receipt'] for r in walk[:j]})
                                     for t in hist[k:k+j]],
                     lost_sources=[hist[a['hits'][i]-1]['action'] for i in lost])
        result['windows'].append(w)
    return result


def fixed(ann,steps,hist,plans,calls):
    # Shared ceiling from the start. Stop at handoff, never splice a historical suffix.
    out={}
    for ceiling in (4,5,6,8):
        end=min(len(steps),ceiling)
        row={'native':dict(proc(ann,steps[:end]),used=end)}
        for arm in ARMS:
            p=plans.get(arm)
            if not p or not p['walk'] or p['at']>=end:
                row[arm]=dict(row['native'],inserted=0)
                continue
            k=p['at']
            walk=p['walk'][:end-k]
            seq=steps[:k]+[calls[t['receipt']] for t in walk]
            need(len(seq)<=end,'Horizon exceeded')
            row[arm]=dict(proc(ann,seq),inserted=len(walk),used=len(seq))
        out[ceiling]=row
    return out


def overlap(frozen,rows):
    # Same snapshot only. Do not align just by action name or by surface similarity.
    active=[a[0] for b,v,a in frozen if a]
    pairs=[]
    for x,a in zip(rows,active,strict=True):
        if x['group']!='quota_miss':
            continue
        for y,b in zip(rows,active,strict=True):
            if y['case']!=x['case'] or y['group']!='correct':
                continue
            n=0
            for left,right in zip(a,b):
                if signature(left)[1:]!=signature(right)[1:]:
                    break
                n+=1
            pairs.append(dict(miss=x['id'],correct=y['id'],equal_prefix=n,
                              next_tools=[r['tools'][n:n+1] for r in (x,y)]))
    return pairs


def evaluate(records,frozen,sent):
    from evaluation import load_ground_truth,prediction_scores,load_process_annotation
    out=[]
    cases={}
    counts=Counter()
    for i,(rec,(b,v,active)) in enumerate(zip(records,frozen,strict=True)):
        c=b['case']
        root=REPO/'process-label/boutique'/c[0]
        label=load_ground_truth(root,c[1])
        def grade(p):
            return prediction_scores([p],label)
        lead=grade(b['draft'][0])
        group=('correct' if lead['JRA'] else 'mechanism' if lead['CA'] else
               'quota_miss' if label['root_cause'] in QUOTA_CAUSES else 'other_object')
        counts[group]+=1
        if not active:
            continue
        steps,plans,calls=active
        ann=load_process_annotation(root,c[1])
        hist=v['history']
        arms={a:compare(ann,steps,hist,p,calls,grade) for a,p in plans.items()}
        need(plans['pods']['at']==1,'Inventory no longer first')
        pods=inventory(steps[0]['observation'])
        full=proc(ann,steps)
        for arm,p in plans.items():
            arms[arm]['actions']=[t['action'] for t in p['walk']]
            arms[arm]['failed_create']=[j for j,t in enumerate(p['walk'],1) if t['failed']]
            arms[arm]['quota_rejection']=[j for j,t in enumerate(p['walk'],1) if t['quota']]
            arms[arm]['zero_ready']=[j for j,t in enumerate(p['walk'],1)
                if t['action']=='GetResources/deployments' and any(
                len(fields)>1 and re.fullmatch(r'0/[1-9]\d*',fields[1])
                for fields in rows(calls[t['receipt']]['observation'],['NAME','READY']).values())]

        row=dict(id=len(out)+1,case=cases.setdefault(c,len(cases)+1),group=group,
                 tools=[x['action'] for x in hist],observed=[x['status'] for x in hist],
                 sent=sent[i],arms=arms,windows=fixed(ann,steps,hist,plans,calls),
                 full=full,pod_count=len(pods),ready=all(p['status']=='Running' and p['ready']==p['expected']
                                               and p['restarts']==0 for p in pods.values()),
                 historical_quota=any(t['quota'] for t in hist),
                 historical_failed=any(t['failed'] for t in hist),
                 historical_gap=[j for j,(s,t) in enumerate(zip(steps,hist),1)
                     if t['action']=='GetResources/deployments' and t['status']=='observed'
                     and any(len(f)>1 and re.fullmatch(r'0/[1-9]\d*',f[1])
                             for f in rows(s['observation'],['NAME','READY']).values())])
        out.append(row)
    return dict(counts=dict(counts),active=out,matched=overlap(frozen,out))


def summary(rows):
    correct=[r for r in rows if r['group']=='correct']
    common=[r for r in correct if set(r['sent'])==set(ARMS)]
    result={}
    for name,group in [('all_correct_active',correct),('common_correct',common),
                       ('quota_miss',[r for r in rows if r['group']=='quota_miss'])]:
        section=dict(n=len(group),cases=len({r['case'] for r in group}))
        for arm in ARMS:
            entries=[r for r in group if arm in r['sent']]
            item=dict(notices=len(entries),cases=len({r['case'] for r in entries}))
            for j,key in [(0,'one'),(-1,'path')]:
                windows=[(r['id'],r['arms'][arm]['windows'][j]) for r in entries]
                pairs=[(i,w) for i,w in windows if w['paired']]
                item[key]=dict(paired=len(pairs),
                    quota_bml=sum({'quota','bml'}<=set(w['after']) for _,w in windows),
                    strict=sum('strict' in w['after'] for _,w in windows),
                    lost_object=[i for i,w in pairs if 'obj' in w['original'] and 'obj' not in w['after']],
                    lost_milestones=[i for i,w in pairs if w['lost']],
                    gained_milestones=[i for i,w in pairs if w['gain']],
                    lost_sources=dict(Counter(s for _,w in pairs for s in w['lost_sources'])),
                    mc_down=[i for i,w in pairs if w['new']['mc']<w['old']['mc']],
                    mc_up=[i for i,w in pairs if w['new']['mc']>w['old']['mc']],
                    closure_lost=[i for i,w in pairs if w['old']['ecr'] and not w['new']['ecr']])
            section[arm]=item
        result[name]=section
    result['delivery']={arm:dict(eligible=sum(arm in r['arms'] for r in rows),
        notices=sum(arm in r['sent'] for r in rows),
        requests=sum(r['sent'][arm]['requests_checked'] for r in rows if arm in r['sent']),
        reads=sum(r['arms'][arm]['reads'] for r in rows if arm in r['arms'])) for arm in ARMS}
    return result


def main():
    if not __debug__:
        raise RuntimeError('Assertions required')
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        root=Path(d)
        _,records=stage(root)
        with engine(REPO) as rt,patch('native_treatment.engine',lambda root:nullcontext(rt)):
            rules=rt.component.load_rules()
            frozen=[capture(r,rt,rules) for r in records]
            need(digest(dump([r[0] for r in frozen]))==BASE and digest(dump([r[1] for r in frozen]))==FIRST,
                 'Historical binding changed')
            sent={i:delivery(records[i],a,root/str(i)) for i,(_,_,a) in enumerate(frozen) if a}
            need(len(sent)==38,'Unexpected cohort')
            binding=digest(dump([[a[1],a[2],sent[i]] for i,(_,_,a) in enumerate(frozen) if a]))
            result=evaluate(records,frozen,sent)
            return dict(base=BASE,immediate=FIRST,freeze=binding,paid_requests=0,
                        summary=summary(result['active']),**result)


if __name__=='__main__':
    print(json.dumps(main(),sort_keys=True,separators=(',',':')))
