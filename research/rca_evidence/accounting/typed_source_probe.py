"""Read-only projection of fresh current worker records. No source/cache/scorer or provider access."""
import json,re
from datetime import datetime
from collections import defaultdict
import typed_source_public as p
import forward_process as f
from request_cost import sections,usage,term,END,STATE,PROM,MENU,H,wire,INTRO,MARK
from typed_menu_sdk_layout import exact_sdk_view
from step_route import state as authoritative_state
from scope_contrast import frame as visible_frame,manifest,manifest_target,pod_identity,args_repr
RULES={'protocol':'7aefc58fe304c4dfedbc7ed3c0dffc286b5a38c231c2e4a3c03c066e80a46e1a','menu':'53729252878af3da136f3639863a6c94cb65c1b52b58d93c1fdbaf3cee87c450','general':[['\n\n## CDEA mechanism-oriented evidence use\n',704,'98f03db95ae0ada03f8c0c362ce93c204e98e79de25b2781d8b2695ce6302747'],['\n\n## CDEA evidence comparison guidance\n',1726,'b009cf809c1f75707e12367d7134fc8becbc4bb6e6b8aac0720f9e25a9a950f7']]}
ERR=(ValueError,TypeError,KeyError,IndexError,OverflowError,RecursionError,AttributeError,SyntaxError)
SCOPE='optional_source_inventory_for_comparison_not_execution_or_causal_proof'

def decode(s):
    def no(v):raise ValueError('unverified')
    return json.loads(s,object_pairs_hook=f.unique_json,parse_constant=no)
def decoder():
    def no(v):raise ValueError('unverified')
    return json.JSONDecoder(object_pairs_hook=f.unique_json,parse_constant=no)
def noun(v):return type(v)is str and len(v)<=253 and bool(re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?',v))
def clean_path(s):return type(s)is str and 0<len(s)<=512 and all(x not in ('','.','..') and re.fullmatch(r'[A-Za-z0-9_.+@-]{1,128}',x) for x in s.split('/'))
def iv(x):return type(x)is int and x!=0

def bind(b,arm,plan,case,model,role):
    e=b['execution'];r=b['result'];ss=b['trace']['steps'];qq=b['requests'];c=(arm==p.ARMS[1]);need=p.need
    need(len(ss)==len(qq)==r['model_calls'] and 0<len(ss)<=200)
    for z in (e,r):
        need(z['cdea'] is c and z['asrs'] is False)
        need(z.get('query_identity_version')==p.IDENTITY if c else 'query_identity_version' not in z)
        need(z.get('cdea_policy_version')=='online_evidence_v1' if c else 'cdea_policy_version' not in z)
        need(z.get('typed_source_version')==p.INQUIRY if c and role!=1 else 'typed_source_version' not in z)
    need(e['fixture'] is False and e['plan_id']==plan and e['arm']==arm and r['case']==case)
    ids=set();out=[]
    for i,(s,q) in enumerate(zip(ss,qq,strict=True),1):
        rid=q.get('response_id');text=q.get('text');prompt=q.get('prompt');need(type(rid)is str and 0<len(rid)<=512 and rid not in ids);ids.add(rid)
        need(type(q['round'])is type(s['step_id'])is int and q['round']==s['step_id']==i and q['model']==model and q['status']=='received' and type(prompt)is str and prompt==s['prompt'] and H(prompt)==q['prompt_sha256'])
        need(type(text)is str and type(s['raw_model_output'])is str and (text if c else text.strip())==s['raw_model_output'])
        out.append(dict(q,text=s['raw_model_output']))
    b=dict(b,requests=out);f._arm(b,arm,plan,case,model) # exact current ledger/obs/advice/state identities and terminal auto prefix
    return b

def projected(frame,request,autos,seen,arm,*,layout_v2=False):
    """Only the verified native protocol suffix, current recorded state, never marker-like text."""
    if type(frame)is not dict:return None,None
    block=frame.get('projection');q=request['prompt']
    try:
        if layout_v2:q=exact_sdk_view(request,autos,INTRO,MARK)
        sections(q,arm,block,autos,seen,RULES)
        mode,_=authoritative_state(block,q,frame)
        if mode=='no_update':return {},0
        p.need(mode!='unknown' and type(block)is str and block.startswith(STATE))
        body=block[len(STATE):];val,n=decoder().raw_decode(body)
        p.need(type(val)is dict and body[:n]==json.dumps(val,separators=(',',':'),allow_nan=False))
        strong=int(mode in ('material_offer','conditional_offer') or type(val.get('optional_prerequisite'))is dict or type(val.get('synthesis_handoff'))is dict)
        return val,strong
    except ERR:return None,None

def legacy_sdk_menu_count(frame,req,auto,seen,by,vis,prior_apps,step,act,arm):
    """A v1-only projection on the same turn. Its count is not a claim about v2 citation or use."""
    v,strong=projected(frame,req,auto,seen,arm)
    if v is None:return None
    try:
        opts=v.get('typed_source_opportunities',[]);p.need(type(opts)is list and len(opts)<=4 and (not opts or frame['mode']=='monitor' and strong==0))
        parsed=[rowspec(z,by,vis) for z in opts];names={z[0] for z in parsed}
        p.need(len(names)==len(parsed) and not names.intersection(prior_apps));prior_apps.update(names)
        for app in names:choice(step,act,app,names)
        return len(parsed)
    except ERR:return None

def sdk_span_coverage(frame,req,auto,seen,arm):
    """0=no GetSourceCode option in a verified SDK citation checkpoint (or no checkpoint), 1=confirmed option, 2=unknown.
    Reports an offered option's tool label only. It does not establish source identity, model citation or use."""
    try:
        q=exact_sdk_view(req,auto,INTRO,MARK);sections(q,arm,frame['projection'],auto,seen,RULES)
        p.need(q.count(END)==1)
        if PROM not in q and MENU not in q:return 0,False
        p.need(q.count(PROM)==1 and q.count(MENU)==1)
        suffix=q.split(END,1)[1];p.need(suffix.count(PROM)==1 and suffix.count(MENU)==1 and suffix.index(PROM)<suffix.index(MENU))
        ds=[r[len(MENU):] for r in q.splitlines() if r.startswith(MENU)];p.need(len(ds)==1);rows=decode(ds[0])
        p.need(type(rows)is list and 1<=len(rows)<=6 and ds[0]==json.dumps(rows,ensure_ascii=False,separators=(',',':'),allow_nan=False))
        p.need(all(type(z)is list and len(z)==3 and type(z[0])is str and re.fullmatch(r'ev_[0-9a-f]{20}',z[0]) and type(z[1])is str and
            type(z[2])is str and 0<len(z[2])<=112 for z in rows));p.need(len({z[0] for z in rows})==len(rows))
        return int(any(z[1]=='GetSourceCode' for z in rows)),True
    except ERR:return 2,False

def receipt(o):return type(o)is dict and o.get('status')=='observed' and not o.get('error') and type(o.get('observation'))is str and bool(o['observation'].strip())
def source_payload(z):
    return receipt(z) and not z['observation'].lstrip().startswith(('Error:', 'Error from server', 'An unexpected error'))
def rowspec(row,by,visible):
    """Validate the actual rendered row. Qualification is not independently inferred."""
    need=p.need
    keys={'tool','arguments','basis_refs','effect_scopes','scope'}
    need(type(row)is dict and (set(row)==keys or set(row)==keys|{'additional_clean_windows_omitted'}))
    args=row['arguments'];need(row['tool']=='ListCodeFiles' and type(args)is dict and set(args)=={'app_name'} and noun(args['app_name']) and row['scope']==SCOPE);app=args['app_name']
    refs=row['basis_refs'];need(type(refs)is list and len(refs)==2 and len(set(refs))==2 and all(iv(k) and k in by and receipt(by[k]) for k in refs))
    scopes=row['effect_scopes'];need(type(scopes)is list and 1<=len(scopes)<=2);windows=set()
    for v in scopes:
        need(type(v)is dict and set(v)=={'app','dimension','window'} and v['app']==app and v['dimension']=='fs_write_bytes' and type(v['window'])is str)
        times=v['window'].split(' ~ ');need(len(times)==2);d=[datetime.fromisoformat(t) for t in times];need(d[0]<=d[1] and all(x.strftime('%Y-%m-%d %H:%M:%S')==t for x,t in zip(d,times,strict=True)));windows.add(v['window'])
    need(len(windows)==len(scopes));om=row.get('additional_clean_windows_omitted',0);need(type(om)is int and 0<=om<=500 and (om>0 if 'additional_clean_windows_omitted' in row else om==0))
    effects=[by[j] for j in refs if by[j]['tool']=='GetAlerts' and by[j]['arguments']=={}];need(len(effects)==1)
    oth=next(by[j] for j in refs if by[j] is not effects[0]);t,a,raw=oth['tool'],oth['arguments'],oth['observation'];need(t in ('GetAppYAML','DescribeResource','GetResources'))
    bvis=None
    # Positive same-app visibility is a conservative supplementary check, not a re-run of CDEA.
    try:
        effect_raw=effects[0]['observation'];p.need(len(effect_raw)<=1048576)
        try:effect=decode(effect_raw)
        except ValueError:effect=args_repr(effect_raw)
        p.need(type(effect)is dict and effect.get('status')=='has_anomalies' and type(effect.get('alert_count'))is int and type(effect.get('alerts'))is list and effect['alert_count']==len(effect['alerts']))
        seen={r['time_range'] for r in effect['alerts'] if r.get('type')=='Service' and r.get('name')==app and any('[fs_write_bytes]' in x for x in r.get('evidence',[]) if type(x)is str)}
        mt=manifest_target(t,a);bound=bool(mt and mt[0]==app and manifest(raw,app))
        if t=='DescribeResource' and type(a.get('resource_type'))is str and a['resource_type'].lower() in ('deployment','deployments','deploy'):
            def field(k):return re.findall(r'(?m)^'+k+r':[ \t]*([^\r\n]+)$',raw)
            bound=bound or a.get('name')==app and a.get('namespace')=='boutique' and field('Name')==[app] and field('Namespace')==['boutique']
        ident=pod_identity((t,a,raw,oth.get('error')));bound=bound or bool(ident and ident[:2]==('boutique',app))
        if bound and windows<=seen and set(refs)<=visible:bvis=1
    except ERR:pass
    return app,len(windows),om,bvis

def listing(row,app):
    if row is None:return 5,None
    if row.get('error') or row.get('status')=='error':return 2,None
    if not receipt(row):return 3,None
    try:
        v=decode(row['observation']);p.need(type(v)is dict and v.get('service')==app and v.get('root')=='code/'+app and type(v.get('files'))is list and 0<len(v['files'])<=200)
        ps=[v['path'] for v in v['files']];p.need(all(clean_path(x) for x in ps) and len(ps)==len(set(ps)))
        return 1,set(ps)
    except ERR:return 3,None

def citation_ready(frame,request,autos,seen,arm):
    """A span offer in arbitrary raw history is not an actual authority suffix."""
    try:
        prompt=request['prompt'];block=frame['projection'];sections(prompt,arm,block,autos,seen,RULES)
        p.need(prompt.count(END)==1 and prompt.count(PROM)==1 and prompt.count(MENU)==1)
        tail=prompt.split(END,1)[1];p.need(tail.count(PROM)==1 and tail.count(MENU)==1 and tail.index(PROM)<tail.index(MENU))
        return True
    except ERR:return False

def cited_at(ref,row,shadow,req,step,vis,authority=False):
    """Positive structured span citation only; no negative use inference."""
    if authority is not True or ref not in vis:return False
    try:
        if not (shadow.get('protocol_requested') is True and shadow.get('protocol_status')=='submitted' and ref in shadow['visible_refs'] and shadow['prompt_sha256']==req['prompt_sha256']):return False
        prompt=req['prompt'];text=req['text'];p.need(text==step['raw_model_output']);raw=row['observation']
        menus=[z.split(': ',1)[1] for z in prompt.splitlines() if z.startswith('Visible evidence spans [ID, tool, excerpt]: ')];blocks=[z[len('Evidence-Proposals: '):] for z in text.splitlines() if z.startswith('Evidence-Proposals: ')]
        if len(menus)!=1 or len(blocks)!=1:return False
        menu,claims=decode(menus[0]),decode(blocks[0]);p.need(type(menu)is list and type(claims)is list)
        for prop in shadow.get('proposals',[]):
            if prop.get('status')!='citation_bound_semantics_unverified':continue
            for ci in prop['citations']:
                if ci.get('ref')!=ref:continue
                start,end,quote=ci['start'],ci['end'],ci['quote'];p.need(type(start)is type(end)is int and 0<=start<end<=len(raw) and type(quote)is str and quote.strip() and raw[start:end]==quote and raw.find(quote)==start and raw.find(quote,start+1)==-1 and ci['observation_sha256']==H(raw) and ci['tool']==row['tool'] and wire(ci['arguments'])==wire(row['arguments']))
                token='ev_'+H(f.canon(['visible-evidence-span-v1',ref,row['tool'],row['arguments'],H(raw),start,end,quote]))[:20]
                if sum(z==[token,row['tool'],quote] for z in menu)!=1:continue
                want=[prop.get(v) for v in ('object','mechanism','condition','direction')]
                if any((a==want+[token,prop.get('interpretation')] if type(a)is list else type(a)is dict and [a.get(v) for v in ('object','mechanism','condition','direction')]==want and a.get('interpretation')==prop.get('interpretation') and a.get('citations')==[{'span_id':token}]) for a in claims):return True
    except ERR:return False
    return False

def action(s,i,n,terminal):
    a=s['action_type']
    if a=='submit':return 'submit_rejected' if s.get('error') else 'terminal_submit' if terminal and i==n else 'unverified_submit'
    return a if a in ('tool','internal','invalid') else 'other'
def choice(s,act,app,apps):
    if act=='tool' and s['action_name']=='ListCodeFiles' and s['action_input']=={'app_name':app}:return 1
    if act=='tool' and s['action_name']=='ListCodeFiles' and type(s['action_input'])is dict and set(s['action_input'])=={'app_name'} and s['action_input']['app_name'] in apps:return 2
    return {'tool':3,'internal':4,'invalid':5,'submit_rejected':6,'terminal_submit':7}.get(act,8)
def alias(d,key,cap):
    if key not in d:p.need(len(d)<cap);d[key]=len(d)+1
    return d[key]

def source_summary(records,prefixes,visall,visibility_ok,q,ss,shadow,citation_authority,terminal,cdea):
    """Actual arm source acquisitions independently of any menu. No cross-arm cause or use inference."""
    lists=[(i,z) for i,z in enumerate(records) if z['tool']=='ListCodeFiles']
    source=[(i,z) for i,z in enumerate(records) if z['tool']=='GetSourceCode']
    approved={};conflicts=set();groups=defaultdict(list)
    for i,z in lists:
        args=z.get('arguments');app=args.get('app_name') if type(args)is dict else None
        if not noun(app) or set(args)!={'app_name'}:continue
        ls,paths=listing(z,app)
        if ls==1:
            if app in approved and approved[app][2]!=z['observation']:conflicts.add(app)
            else:approved.setdefault(app,(i,paths,z['observation']))
    for i,z in source:
        args=z.get('arguments');app=args.get('app_name') if type(args)is dict else None
        if not noun(app) or set(args)!={'app_name','file_path'} or app not in approved or app in conflicts:continue
        if i>approved[app][0] and args['file_path'] in approved[app][1] and source_payload(z):groups[(app,args['file_path'])].append(z)
    consistent=[];conflicted_paths=0
    for g in groups.values():
        if len({H(z['observation']) for z in g})==1:consistent.append(g)
        else:conflicted_paths+=1
    nx=ev=te=ci=0;n=len(ss)
    for g in consistent:
        refs={z['step'] for z in g};first=next((j for j,pr in enumerate(prefixes) if refs&pr),None);got={j for j,v in enumerate(visall) if refs&v}
        nx+=int(first is not None and first in got);ev+=int(bool(got));te+=int(terminal and n-1 in got)
        if cdea:ci+=int(any(cited_at(z['step'],z,shadow[j],q[j],ss[j],visall[j],citation_authority[j]) for z in g for j in got))
    term_=te if terminal and visibility_ok[-1] else None
    return [sum(z['step']>0 for _,z in lists),sum(z['step']<0 for _,z in lists),len(set(approved)-conflicts),len(conflicts),sum(z['step']>0 for _,z in source),sum(z['step']<0 for _,z in source),len(consistent),conflicted_paths,nx,ev,term_,ci if ci else None,len(consistent)-nx,len(consistent)-ev,len(consistent)-term_ if term_ is not None else None]

def arm_report(blob,arm,case,model,plan,role,appids,receiptids,*,layout_v2=False,extra=None):
    b=bind(blob,arm,plan,case,model,role);tr,r,q=b['trace'],b['result'],b['requests'];ss=tr['steps'];n=len(ss);c=arm==p.ARMS[1];enabled=c and role!=1;terminal=term(tr,r)
    native={s['step_id']:(s['action_name'],s['action_input'],s.get('observation'),s.get('error')) for s in ss if s['action_type']=='tool'}
    obs=b.get('observations',[]);by={z['step']:z for z in obs};frames=r.get('online_evidence',{}).get('frames',[]);shadow=r.get('online_evidence',{}).get('semantic_shadow',{}).get('frames',[])
    if c:p.need(type(shadow)is list and len(shadow)==n and len(frames)==n and len(obs)<=400 and all(type(z)is dict for z in shadow))
    visall=[];visibility_ok=[];frame_ok=[];prefixes=[];citation_authority=[];rows=[];menus=[];seen=set();seen_apps=set();selected=set();all_apps=[];spontaneous=0
    auto={};lastpref=0
    old_apps=set();old_counts=[];spans=[0,0,0]
    for i,(s,req) in enumerate(zip(ss,q,strict=True),1):
        frame=frames[i-1] if c else None;pref=frame['prefix'] if c else 0;p.need(type(pref)is int and lastpref<=pref<=len(obs));prior=lastpref;lastpref=pref
        before={z['step']:z for z in obs[:pref]};auto={k:(z['tool'],z['arguments'],z['observation'],z.get('error') or (z['status']!='observed')) for k,z in before.items() if k<0}
        auto_section={k:before[k] for k in auto};visible=set();parsed_visibility=False
        try:visible,unc=visible_frame(req['prompt'],native,auto,i);visible-=unc;parsed_visibility=True
        except ERR:pass
        visibility_ok.append(parsed_visibility)
        if c:
            sf=shadow[i-1];p.need(sf['step']==i and sf['prompt_sha256']==req['prompt_sha256'] and type(sf['visible_refs'])is list);visible &= {z for z in sf['visible_refs'] if iv(z)}
        prefixes.append(set(before) if c else {k for k in native if k<i});visall.append(visible)
        val,strong=projected(frame,req,auto_section,seen,arm,layout_v2=layout_v2) if c else (None,None);frame_ok.append(val is not None)
        if c and not enabled:
            if val is not None and 'typed_source_opportunities' in val:p.need(type(val['typed_source_opportunities'])is list and not val['typed_source_opportunities'])
            strong=None
        if layout_v2 and enabled:
            old_counts.append(legacy_sdk_menu_count(frame,req,auto_section,seen,before,visible,old_apps,s,action(s,i,n,terminal),arm))
        if layout_v2 and c:
            sc,cert=sdk_span_coverage(frame,req,auto_section,seen,arm);spans[sc]+=1;citation_authority.append(cert)
        else:citation_authority.append(citation_ready(frame,req,auto_section,seen,arm) if c else False)
        seen.update(auto)
        act=action(s,i,n,terminal);t=s['action_name'];raw=s.get('observation');args=s.get('action_input');err=s.get('error');eid=None;ret=0
        if act=='tool':
            ret=2 if err or raw is None or raw=='' else 3 if type(raw)is str and raw else 2
            if c and receipt(by.get(i)):ret=1
            if ret in (1,3) and type(raw)is str and type(args)is dict and t in p.TOOLS[1:]:eid=alias(receiptids,(t,wire(args),H(raw)),2000)
        show=None;local=[]
        if enabled and val is not None:
            try:
                options=val.get('typed_source_opportunities',[]);p.need(type(options)is list and len(options)<=4 and (not options or frame['mode']=='monitor' and strong==0));parsed=[rowspec(z,before,visible) for z in options]
                names={z[0] for z in parsed};p.need(len(names)==len(parsed) and not names.intersection(seen_apps));seen_apps.update(names)
                for app,win,om,bv in parsed:
                    ch=choice(s,act,app,names);aid=alias(appids,app,1000);local.append((i,aid,app,win,om,bv,ch));
                    if ch==1:selected.add(i)
                show=len(parsed);menus.extend(local)
            except ERR:show=None;strong=None
        if act=='tool' and t=='ListCodeFiles' and type(args)is dict and set(args)=={'app_name'} and noun(args['app_name']) and i not in selected and (not layout_v2 or not enabled or show is not None):spontaneous+=1
        u=usage(req.get('usage'),s);P,C,T,R,K=u
        if None in (P,C,T) or P+C!=T:P=C=R=K=None
        mode=p.MODE.index(frame.get('mode')) if c and frame.get('mode') in p.MODE else 1 if not c else 0
        axes=[None]*4
        if c:
            try:
                actions=r['online_evidence']['state']['A'][prior:pref];p.need(len(actions)==pref-prior);axes=[0]*4
                for action_row in actions:
                    rr=action_row['ref'];at=action_row['effect']['attributed'];p.need(type(at)is list)
                    counted=set()
                    for v in at:
                        p.need(type(v)is dict and v.get('condition') in ('B','M','L','X') and v.get('after') in ('supported','refuted','unknown','conflict') and v.get('before') in (None,'supported','refuted','unknown','conflict') and type(v.get('refs'))is list and all(iv(ref) for ref in v['refs']) and type(v.get('candidate'))is str and bool(v['candidate']))
                        if v['after'] not in ('supported','refuted') or v.get('before')==v['after'] or rr not in v['refs']:continue
                        k=(v['candidate'],v['condition'],v.get('before'),v['after'])
                        if k not in counted:axes['BMLX'.index(v['condition'])]+=1;counted.add(k)
                p.need(all(v<=1000 for v in axes))
            except ERR:axes=[None]*4
        rows.append([p.ACT.index(act),p.TOOLS.index(t) if t in p.TOOLS else 0,eid,ret,mode,strong,show,*axes,P,C,R,K])
    public=[]
    for i,aid,app,win,om,bv,ch in menus:
        later=int(any(j>i and tool=='ListCodeFiles' and args=={'app_name':app} for j,(tool,args,_,_) in native.items()))
        ls=None;attrs=[None]*7;cov=None;unconfirmed=[None]*3
        if ch==1:
            ls,paths=listing(by.get(i),app)
            if ls==1:
                try:
                    # All source actions/returns must occur after this exact valid listing. Conflicts are unknown.
                    later_lists=[z for z in obs[obs.index(by[i])+1:] if z['tool']=='ListCodeFiles' and z['arguments']=={'app_name':app} and receipt(z)]
                    p.need(all(z['observation']==by[i]['observation'] for z in later_lists))
                    sources=[z for z in obs[obs.index(by[i])+1:] if z['tool']=='GetSourceCode' and type(z['arguments'])is dict and set(z['arguments'])=={'app_name','file_path'} and z['arguments']['app_name']==app and z['arguments']['file_path'] in paths]
                    groups=defaultdict(list)
                    for z in sources:groups[z['arguments']['file_path']].append(z)
                    observed=[]
                    for group in groups.values():
                        good=[z for z in group if source_payload(z)];p.need(len({z['observation_sha256'] for z in good})<=1)
                        if good:observed.append(good)
                    nt=sum(z['step']>0 for z in sources);at=len(sources)-nt;ob=len(observed);nx=ev=te=ci=0
                    for g in observed:
                        refs={z['step'] for z in g};first=next((j for j,prefix in enumerate(prefixes) if refs&prefix),None)
                        got={j for j,v in enumerate(visall) if refs&v};nx+=int(first is not None and first in got);ev+=int(bool(got));te+=int(n-1 in got and terminal)
                        ci+=int(any(cited_at(z['step'],z,shadow[j],q[j],ss[j],visall[j],citation_authority[j]) for z in g for j in got))
                    term_=te if terminal and visibility_ok[-1] else None;attrs=[nt,at,ob,nx,ev,term_,ci if ci else None];cov=1;unconfirmed=[ob-nx,ob-ev,ob-term_ if term_ is not None else None]
                except ERR:ls=4;attrs=[None]*7;cov=None
        public.append([i,aid,win,om,bv,ch,ls,later,*attrs,cov,*unconfirmed])
    autos=[]
    for z in obs:
        k=z['step']
        if k>0:continue
        first=next((j+1 for j,pr in enumerate(prefixes) if k in pr),None);delivered=next((j+1 for j,vs in enumerate(visall) if k in vs),None) if receipt(z) else None
        ret=1 if receipt(z) else 2 if z.get('error') or z.get('status')=='error' or not z.get('observation') else 3
        eid=alias(receiptids,(z['tool'],wire(z['arguments']),H(z['observation'])),2000) if ret==1 else None
        autos.append([first,p.TOOLS.index(z['tool']) if z['tool'] in p.TOOLS else 0,eid,ret,delivered])
    uu,cc=p.totals(rows)
    records=obs if c else [dict(step=k,tool=t,arguments=a,observation=raw,error=err,status='observed' if type(raw)is str and bool(raw.strip()) and not err else 'unknown') for k,(t,a,raw,err) in native.items()]
    general_source=source_summary(records,prefixes,visall,visibility_ok,q,ss,shadow,citation_authority,terminal,c)
    if layout_v2 and extra is not None:extra.update(old=old_counts if enabled else None,spans=spans if c else None)
    return dict(rows=rows,autos=autos,menus=public,encoding='rows',usage=uu,coverage=cc,source_summary=general_source,auto_tools=sum(z['step']<0 for z in obs),native_tools=len(native)-sum(x[3]=='Shared tool budget exhausted' for x in native.values()),source_spontaneous=spontaneous,menu_coverage=[sum(z[6] is not None for z in rows),n],frame_coverage=[sum(frame_ok),n],visibility_parse_coverage=[sum(visibility_ok),n])

def summarize(plan,case,states,blobs,model,role,*,layout_v2=False):
    arms=p.ordered_arms(role);x=p.blank(role,[p.STATUS.index(states.get((case,a),'missing')) for a in arms]);appids={};receiptids={}
    old_counts=[None]*len(arms);span_coverage=[None]*len(arms)
    for ai,arm in enumerate(arms):
        if states.get((case,arm))!='completed':continue
        save_app=dict(appids);save_rec=dict(receiptids)
        try:
            extra={};x['arms'][ai]=arm_report(blobs[case,arm],arm,case,model,plan,role,appids,receiptids,layout_v2=layout_v2,extra=extra)
            # Local arm structural validation independent of peer, before publishing any hints.
            y=dict(x,arms=[v if k==ai else None for k,v in enumerate(x['arms'])]);p.fit(decode(json.dumps(y)))
            if layout_v2:old_counts[ai]=extra['old'];span_coverage[ai]=extra['spans']
        except ERR:appids=save_app;receiptids=save_rec;x['arms'][ai]=None
    if not any(x['arms']):return p.version_report(p.missing(role,x['states']),layout_v2)
    try:return p.version_report(p.fit(x),layout_v2,old_counts,span_coverage)
    except ERR:return p.version_report(p.missing(role,x['states']),layout_v2)
