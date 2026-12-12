"""Offline projection of every charged diagnostic step. Never export raw model text or observations."""
import json,sys,hashlib,re
from pathlib import Path
from collections import Counter
root=Path(sys.argv[1])
read=lambda path:json.loads(path.read_text())
def tag(x):
    return x if isinstance(x,str) and re.fullmatch(r"[a-zA-Z0-9_./-]{1,95}",x) else '-'
def action(tool,args):
    args=args if isinstance(args,dict) else {}
    if tool=='ReuseObservation':return 'reuse/'+str(args.get('source_step'))
    parts=[tag(tool)]+[tag(args[k]) for k in ('resource_type','app_name','node_name','service_name','name','pod_name','file_path') if args.get(k)]
    return ':'.join(parts)+('~wide' if args.get('output_wide') else '')+('~labels' if args.get('show_labels') else '')
def kinds(row):
    return [tag(row.get(k)) for k in ('root_cause','fault_object')]
AUTO='## Recorded CDEA automatic observations\n'
FRONT='## CDEA current investigation options\n'
for a in read(root/'plan.json')['assignments']:
    for arm in a['arms']:
        path=root/a['case']/arm
        trace=read(path/'trace.json')
        result=read(path/'result.json')
        events=read(path/'reviews.json') if 'asrs' in arm else []
        advice=read(path/'advice.json') if 'cdea' in arm else []
        observations=read(path/'observations.json') if arm!='native_baseline' else []
        charged={v['model_call'] for e in events for v in e.get('review_attempts',[]) if v.get('model_call')}
        allrows=[json.loads(l) for l in (path/'model.jsonl').read_text().splitlines() if l.strip()]
        rows=[r for r in allrows if r['round'] not in charged and r.get('request_kind')!='performance_semantic_shadow']
        assert len(rows)==len(trace['steps'])
        steps=[]
        flags=Counter()
        seen=set()
        receipts={}
        for r in advice:
            x=(r.get('read') or {}).get('receipt') or {}
            if x.get('step') is not None:receipts[x['step']]=[r.get('source_step'),tag(r.get('trigger') or 'advance'),tag((r.get('diagnostic_question') or 'none').split()[-1])]
        obs=[[o['step'],action(o['tool'],o['arguments']),len(o['observation']),o['observation_sha256'][:7],bool(o.get('error')),receipts.get(o['step'])] for o in observations]
        chars=Counter()
        checked={}
        for o in observations:
            if o["step"]<0:checked[o["step"]]=o
        over=[]
        actual=[]
        for step,row in zip(trace['steps'],rows):
            p=row['prompt']
            assert hashlib.sha256(p.encode()).hexdigest()==row['prompt_sha256']
            u=row['usage']
            if u["completion_tokens"]>4096:
                over.append([row["round"],u["completion_tokens"],(u.get("completion_tokens_details") or {}).get("reasoning_tokens"),tag(row.get("finish_reason"))])
            actual.append([tag(step.get('action_type')),int(bool(step.get('error')))])
            flags.update({f:1 for f in ('path_scoped_network_delay','path_scoped_packet_loss_rate','direct_discriminators','no_validated_acquisition_path','explain_network_scope_and_mechanism','## CDEA investigation progress','## CDEA unresolved comparison progress','## CDEA next-action comparison checkpoint','## CDEA local mechanism evidence comparison','node_comparison','placement_of:','tcp_retransmission','## CDEA scoped cross-channel inputs','## CDEA evidence comparison guidance') if f in p})
            auto=json.JSONDecoder().raw_decode(p.rsplit(AUTO,1)[1])[0] if AUTO in p else []
            new=[]
            for o in auto:
                original=checked[o['ref']]
                assert o['tool']==original['tool'] and o['arguments']==original['arguments']
                assert hashlib.sha256(o['observation'].encode()).hexdigest()==original['observation_sha256']
                if o['ref'] not in seen:
                    new.append(o['ref'])
                    seen.add(o['ref'])
                else:chars['repeat_observation']+=len(o['observation'])
                chars['observation']+=len(o['observation'])
            chars['prompt']+=len(p)
            if AUTO in p:chars['auto_payload']+=len(p.rsplit(AUTO,1)[1])
            if '## CDEA ' in p:chars['cdea_section']+=len(p.split('## CDEA ',1)[1].split(AUTO)[0])
            opts=None
            if FRONT in p:
                opt=next((json.loads(l) for l in p.split(FRONT,1)[1].splitlines() if l.startswith('{') and 'admitted_options' in l),None)
                if opt is not None:
                    opts=[action(o['tool'],o['arguments']) for o in opt['admitted_options']+([opt['conditional_comparison_option']] if opt['conditional_comparison_option'] else [])]
            name=action(step.get('action_name') or step['action_type'],step.get('action_input'))
            steps.append([step['step_id'],name,u['prompt_tokens'],u['completion_tokens'],new,opts,bool(step.get('error')),len(str(step.get('observation') or '')),row['prompt_sha256'][:9]])
        events_q=[[e['step'],tag(e['question'][0]),tag(e['state']),e['since']] for e in result.get('comparison_progress',[])]
        pred=result.get('predictions') or ((events[-1].get('draft') or {}).get('top_3_predictions') if events else []) or []
        print('TRACE '+json.dumps(dict(case=a['case'].split('/')[-1],arm=arm,over=over,actual=actual,steps=steps,obs=obs,flags=flags,chars=chars,events=events_q,
             unseen=[o[0] for o in obs if o[0]<0 and o[0] not in seen],pred=[kinds(r) for r in pred],
             advice=Counter(tag(r.get('status')) for r in advice)),separators=(',',':')))
