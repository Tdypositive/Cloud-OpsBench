"""Draft ONLY. Complete numbered actions with in-pair aliases and explicit evidence boundaries; no I/O."""
import json,re
from request_cost import ARMS,STATE,END,H,wire,num,term,need
from scope_contrast import frame,rooted
from declared_evidence import citation

TOOLS=('SelectSymptom','Submit','ReuseObservation','CheckNodeServiceStatus','CheckServiceConnectivity','DescribeResource','GetAlerts','GetAppYAML','GetClusterConfiguration','GetErrorLogs','GetRecentLogs','GetResources','GetServiceDependencies','GetSourceCode','ListCodeFiles')
RES={'po':'pod','pod':'pod','pods':'pod','service':'service','services':'service','svc':'service','deployment':'deployment','deployments':'deployment','deploy':'deployment','node':'node','nodes':'node','no':'node','rs':'replicaset','replicaset':'replicaset','replicasets':'replicaset'}
MODES=('initial','monitor','material_offer','conditional_offer','pause_unchanged')
VER=('unknown','supported','refuted','conflict')
FAM={'GetResources':'inventory','DescribeResource':'description','GetAlerts':'alerts','GetRecentLogs':'log','GetErrorLogs':'log','GetAppYAML':'manifest','ListCodeFiles':'source_list','GetSourceCode':'source_file','GetServiceDependencies':'dependency','CheckNodeServiceStatus':'node_service','CheckServiceConnectivity':'connectivity','GetClusterConfiguration':'configuration'}
ATOM=re.compile(r'[a-z0-9](?:[-a-z0-9.]{0,251}[a-z0-9])?\Z')
def alias(store,key):
    if key not in store:
        if len(store)>=2000:return None
        store[key]=len(store)+1
    return store[key]
def target(tool,a,env):
    """Pair-relative *requested view*, not an observed Kubernetes identity. No sharing across tool classes."""
    atom=lambda v:type(v)is str and ATOM.fullmatch(v)
    if type(a)is not dict:return None
    z=dict(a)
    if tool in ('DescribeResource','GetResources'):
        k=a.get('resource_type');kind=RES.get(k.lower()) if type(k)is str else None
        nm=a.get('name');ns=a.get('namespace')
        if not kind or not atom(nm) or not (atom(ns) or ns is None and kind=='node'):return None
        z['resource_type']=kind
    elif tool in ('GetRecentLogs','GetErrorLogs','CheckServiceConnectivity'):
        if not (atom(a.get('service_name')) and atom(a.get('namespace'))):return None
        if tool=='CheckServiceConnectivity' and not(type(a.get('port'))is int and 1<=a['port']<=65535):return None
    elif tool in ('ListCodeFiles','GetSourceCode','GetAppYAML'):
        if not atom(a.get('app_name')):return None
        if tool=='GetSourceCode' and not rooted(a.get('file_path')):return None
    elif tool=='GetServiceDependencies':
        if not atom(a.get('service_name')):return None
    elif tool=='CheckNodeServiceStatus':
        if not (atom(a.get('service_name')) and atom(a.get('node_name'))):return None
    else:return None
    # Exact every other argument, including port/path/filter/mode. Do not unify App catalog with a named Deployment view.
    return alias(env[0],(tool,wire(z)))

PAUSE=("\nThe tracked comparison is unchanged and the planner offers no material read. "
       "Set that line of inquiry aside until a distinguishing observation or path appears. "
       "Investigate other explanations only on independent evidence. Keep unresolved alternatives explicit. "
       "This does not establish truth or authorize submission.")
FRONT=("\n\n## CDEA current investigation options\n"
       "These are current admitted material evidence actions, not required actions or causal findings. "
       "Choose a new action only if relevant to the unresolved diagnosis. "
       "A conditional option is an observation-bound comparison input, not a verified mechanism or required action. "
       "If neither admitted nor conditional options are listed, no material action is offered by the current CDEA plan; "
       "this does not establish sufficiency, exclude other native investigations or authorize Submit. "
       "Reconsider the evidence already present and use the ordinary diagnostic protocol.\n")
def state(block,p,capture=None):
    """Only unambiguous native protocol suffix and separately recorded mode/prefix. Missing is not no update."""
    bad=['unknown',None]
    if type(capture)is not dict or type(p)is not str or p.count(END)!=1:return bad
    outer=p.split(END,1)[1];prefix=capture.get('prefix');frame_mode=capture.get('mode');hand=capture.get('synthesis_handoff')
    if type(prefix)is not int or prefix<0 or type(hand)is not bool:return bad
    if block=='':return ['no_update',None] if prefix==0 and frame_mode=='initial' and not hand and STATE not in p else bad
    if (type(block)is not str or not block.startswith(STATE) or p.count(STATE)!=1 or outer.count(block)!=1 or prefix<=0):return bad
    rest=outer.partition(block)[2]
    if rest and not rest.startswith(('\n\n## ','\n\nThe complete automatic observations below')):return bad
    try:
        body=block[len(STATE):];val,end=json.JSONDecoder().raw_decode(body);suffix=body[end:]
        need(type(val)is dict and body[:end]==json.dumps(val,separators=(',',':'),allow_nan=False))
        mode=val['mode'];need(mode==frame_mode and mode in MODES[1:] and type(val['recent'])is list and num(val['omitted']) is not None and type(val['unchanged_goals'])is list)
        if hand:need(suffix==PAUSE and type(val.get('synthesis_handoff'))is dict)
        elif mode in ('material_offer','conditional_offer'):
            need(suffix.startswith(FRONT));data=json.loads(suffix[len(FRONT):]);need(type(data)is dict and set(data)=={'scope','admitted_options','conditional_comparison_option','additional_options_not_listed'} and data['scope']=='current_material_cdea_plan_not_exhaustive_native_action_space' and type(data['admitted_options'])is list and (data['conditional_comparison_option'] is None or type(data['conditional_comparison_option'])is dict) and num(data['additional_options_not_listed']) is not None and suffix==FRONT+json.dumps(data,ensure_ascii=False,sort_keys=True,allow_nan=False))
        else:need(not suffix)
    except (KeyError,TypeError,ValueError,RecursionError):return bad
    # Largest DISTINCT explicitly displayed N-way contrast in a single row/group; never add together separate comparisons.
    sizes=[];co=val.get('candidate_claim_comparison')
    if type(co)is dict and type(co.get('changed'))is list:
        for group in co['changed']:
            if type(group)is dict and type(group.get('candidates'))is list and all(type(x)is str and x for x in group['candidates']):
                sizes.append(len(set(group['candidates'])))
    co=val.get('stalled_candidate_comparison')
    if type(co)is dict and type(co.get('rows'))is list:
        rs=co['rows']
        if all(type(z)is dict and type(z.get('candidate'))is str and z['candidate'] for z in rs):sizes.append(len({z['candidate'] for z in rs}))
    biggest=max(sizes,default=0)
    return [mode,biggest if 2<=biggest<=200 else None]
def visible(p,native,receipts,i):
    try:return frame(p,native,receipts,i)
    except (TypeError,ValueError,KeyError,IndexError,RecursionError,SyntaxError):return set(),set(native)|set(receipts)
def statement(tool,args,raw,err):
    """No free-text classification. Exact scope identity + complete structured field only (or default-table row count)."""
    if err:return ['tool_error',None]
    if raw is None or raw=='':return ['no_payload',None]
    if not isinstance(raw,str):return ['unknown',None]
    kind=FAM.get(tool,'other')
    if tool=='GetResources':
        # A complete native table format, not a header substring in source/logs. No attribution to an arbitrary row.
        heads={'pod':('NAME','READY','STATUS','RESTARTS','AGE'),'service':('NAME','TYPE','CLUSTER-IP','EXTERNAL-IP','PORT(S)','AGE'),'deployment':('NAME','READY','UP-TO-DATE','AVAILABLE','AGE'),'replicaset':('NAME','DESIRED','CURRENT','READY','AGE'),'node':('NAME','STATUS','ROLES','AGE','VERSION')};k=args.get('resource_type');typ=RES.get(k.lower()) if type(k)is str else None
        lines=raw.splitlines()
        if lines and tuple(lines[0].split())==heads.get(typ) and all(k not in args or args[k] is False for k in ('output_yaml','output_wide','show_labels')):
            n=len(lines[0].split());parsed=[l.split() for l in lines[1:]]
            if len(parsed)<=500 and all(len(z)==n and ATOM.fullmatch(z[0]) for z in parsed):return ['default_table_rows',len(parsed)]
    if tool=='DescribeResource' and isinstance(args.get('resource_type'),str) and RES.get(args['resource_type'].lower())=='pod':
        lines=raw.splitlines()
        def f(k):
            v=[l.split(':',1)[1].strip() for l in lines if l.startswith(k+':')]
            return v[0] if len(v)==1 else None
        if args.get('name') and args.get('namespace') and f('Name')==args['name'] and f('Namespace')==args['namespace'] and f('Status') in ('Pending','Running','Succeeded','Failed','Unknown'):
            return ['same_named_pod_phase',f('Status')]
    if tool=='GetAppYAML':
        from scope_contrast import manifest
        if isinstance(args.get('app_name'),str):
            m=manifest(raw,args['app_name'])
            if m:return ['bound_manifest_container_count',len(m[2])]
    return ['payload_'+kind,None]  # Presence only; no automatic abnormality/causality or inferred adoption.
def pair(blobs,plan,case,model):
    import forward_process as f
    env=({}, {}, {}, {});result={};keys={};reads={}
    for arm in ARMS:
        env_before=tuple(x.copy() for x in env)
        try:
            b=blobs[arm];f._arm(b,arm,plan,case,model)
            tr,r,q=b['trace'],b['result'],b['requests'];st=tr['steps'];ok=term(tr,r);C=arm==ARMS[1];obs=b.get('observations',[]);online=r.get('online_evidence',{})
            native={s['step_id']:(s['action_name'],s['action_input'],s.get('observation'),s.get('error')) for s in st if s['action_type']=='tool'}
            out=[];edges=[];rd=set();seen=0
            for i,(s,a) in enumerate(zip(st,q,strict=True),1):
                need(s['step_id']==a['round']==i and a['prompt']==s['prompt'] and a['text']==s['raw_model_output'])
                name=s.get('action_name');t=name if name in TOOLS else 'other'
                args=s.get('action_input');has_args=type(args)is dict;args=args if has_args else {}
                permitted=has_args and t not in ('Submit','other','ReuseObservation') and s['action_type'] in ('tool','internal')
                # Exact query key comparison includes arguments but never publishes their string or a stable hash.
                query=alias(env[1],(t,wire(args))) if permitted else None;target_id=target(t,args,env) if permitted else None
                action='failed_submit' if t=='Submit' and s.get('error') else 'terminal_submit' if t=='Submit' and i==len(st) and ok else 'unverified_submit' if t=='Submit' else 'tool' if s['action_type']=='tool' else 'invalid' if s['action_type']=='invalid' else 'internal' if s['action_type']=='internal' else 'other'
                edges.append((t,query,action))
                raw=s.get('observation');err=s.get('error')
                ret=statement(t,args,raw,err) if action=='tool' else ['not_tool',None]
                obs_id=alias(env[2],(t,wire(args),H(raw))) if permitted and action=='tool' and not err and isinstance(raw,str) and raw.strip() else None
                if obs_id is not None:rd.add(obs_id)
                auto=[];changes=[];exposure=None;declared=None;mode='not_applicable';contrast=None
                if C:
                    fr=online['frames'][i-1];prefix=fr['prefix'];mode,contrast=state(fr.get('projection'),s['prompt'],fr)
                    receipts={o['step']:(o['tool'],o['arguments'],o['observation'],o.get('error')) for o in obs[:prefix] if o['step']<0}
                    vis,unc=visible(s['prompt'],native,receipts,i)
                    sf=online.get('semantic_shadow',{}).get('frames')
                    if isinstance(sf,list) and len(sf)==len(st):declared=citation(sf[i-1],a,{**native,**receipts})
                    # Only name the actually acquired receipts in this interval before action i; retain no raw content.
                    for o,z in zip(obs[seen:prefix],online['state']['A'][seen:prefix],strict=True):
                        ref=o['step'];need(ref==z['ref'])
                        if ref<0:
                            nt=o['tool'] if o['tool'] in TOOLS else 'other';arg=o['arguments'];auto.append([ref,nt,target(nt,arg,env),statement(nt,arg,o['observation'],o.get('error')),None if ref in unc or o.get('error') else ref in vis])
                        for edge in z.get('effect',{}).get('attributed',[]):
                            if edge.get('condition') in ('B','M','L','X') and edge.get('before') in VER and edge.get('after') in VER and edge['before']!=edge['after'] and ref in edge.get('refs',[]) and isinstance(edge.get('candidate'),str):
                                changes.append([ref,alias(env[3],edge['candidate']),edge['condition'],edge['before'],edge['after']])
                    exposure=(i-1 in vis) if i-1 in native and not native[i-1][3] and i-1 not in unc else None;seen=prefix
                else:
                    vis,unc=visible(s['prompt'],native,{},i);exposure=(i-1 in vis) if i-1 in native and not native[i-1][3] and i-1 not in unc else None
                out.append([i,action,t,query,target_id,obs_id,ret,exposure,mode,contrast,auto,changes,declared])
            result[arm]=out;keys[arm]=edges;reads[arm]=rd
        except (ValueError,KeyError,TypeError,IndexError,RecursionError,OverflowError,AttributeError,SyntaxError):env=env_before;result[arm]=None
    difference=['unavailable',None];paired=None
    if all(a in keys for a in ARMS):
        difference=first_difference(*(keys[k] for k in ARMS))
        common=reads[ARMS[0]] & reads[ARMS[1]];paired=sorted(common)
    return {'arms':result,'first_comparable_action_difference':difference,'shared_exact_native_read_aliases':paired}

def first_difference(a,b):
    """A first difference requires that ALL prior native choices were comparable and equal; Submit payload never released/compared."""
    for i,(x,y) in enumerate(zip(a,b),1):
        t,q,act=x;u,v,other=y
        if act!=other:return ['verified_difference',i]
        if t=='other' or u=='other' or act in ('other','invalid'):return ['incomparable_at',i]
        if t!=u:return ['verified_difference',i]
        if q is None or v is None:return ['incomparable_at',i]
        if q!=v:return ['verified_difference',i]
    return ['verified_length_difference',min(len(a),len(b))+1] if len(a)!=len(b) else ['same_comparable_sequence',None]
