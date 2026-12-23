"""Prospective only: deterministic, read-only extra on fresh supervisor-verified worker records. No I/O."""
import hashlib,json
ARMS=('native_baseline','native_cdea')
ACTIONS=('tool','internal','invalid','terminal_submit','submit_rejected','other','unknown')
U=('sdk_prompt_tokens','sdk_completion_tokens','sdk_total_tokens','sdk_reasoning_tokens','sdk_cached_prompt_tokens')
C=('input_chars','native_skill_chars','native_history_chars','native_other_chars','state_frontier_chars','general_chars','comparison_other_chars','progress_chars','citation_chars','auto_envelope_chars','auto_new_body_chars','auto_repeat_body_chars','auto_new_count','auto_repeat_count')
COL=('request','response_action',*U,*C,'native_confirmed_tool_raw_chars','native_unbound_tool_receipts')
STATE='\n\n## CDEA evidence update\n'
PROG='\n\n## CDEA investigation progress\n'
PROM='\n\n## Optional evidence extraction\n'
MARK='\n\n## Recorded CDEA automatic observations\n'
INTRO='\n\nThe complete automatic observations below are already acquired evidence. Inspect them directly; do not call a tool merely to reread an identical receipt. Only request a materially different observation when needed. Reuse bookkeeping is not a callable tool.'
HIST='## Previous Steps\n'; CASE='\n\n## Current Case\n'; SKILL='## Symptom Selection\n'; AFTER='\n\n## Final Diagnosis Output Requirement\n'
END='Action Input: <the strict JSON object specified in Final Diagnosis Output Requirement>\n'
LAST='\n\n## Output Protocol\n'
MENU='Visible evidence spans [ID, tool, excerpt]: '
def need(x):
    if not x:raise ValueError('unavailable')
def num(x):return x if type(x) is int and 0<=x<=2147483647 else None
def H(s):return hashlib.sha256(s.encode()).hexdigest()
def wire(o):return json.dumps(o,separators=(',',':'),ensure_ascii=False,sort_keys=True,allow_nan=False)
def cut(s,m):need(s.count(m)==1);return s.split(m,1)
def usage(v,s):
    v=v if isinstance(v,dict) else {}
    def sub(k,f):
        d=v.get(k);return num(d.get(f)) if isinstance(d,dict) else None
    p,c,t=(num(v.get(k)) for k in ('prompt_tokens','completion_tokens','total_tokens'))
    r,k=sub('completion_tokens_details','reasoning_tokens'),sub('prompt_tokens_details','cached_tokens')
    if p is not None and c is not None and t is not None and p+c!=t:return [None]*5
    # Trace input/output are a corroboration of the same worker response, not a server/billing attestation.
    for measured,key in ((p,'input_tokens'),(c,'output_tokens')):
        if s.get(key) is not None and (num(s[key]) is None or measured is not None and measured!=s[key]):return [None]*5
    if r is not None and c is not None and r>c:r=None
    if k is not None and p is not None and k>p:k=None
    return [p,c,t,r,k]
def sections(p,arm,state,autos,seen,rules):
    left,f=cut(p,END);native=left+END
    need(H('## Output Protocol\n'+cut(native,LAST)[1])==rules['protocol'])
    h=len(HIST+cut(cut(native,HIST)[1],CASE)[0]);k=len(SKILL+cut(cut(native,SKILL)[1],AFTER)[0])
    need(native.index(SKILL)<native.index(AFTER)<native.index(HIST)<native.index(CASE))
    v=[len(p),k,h,len(native)-k-h,0,0,0,0,0,0,0,0,0,0]
    if arm==ARMS[0]:need(not f and not state and not autos);return v
    need(type(state)is str)  # A missing frame is not verified absence of a section.
    if autos:
        f,buf=cut(f,INTRO+MARK);arr=json.loads(buf)
        need(isinstance(arr,list) and [z['ref'] for z in arr]==list(autos) and buf==json.dumps(arr,ensure_ascii=False,separators=(',',':')))
        for a in arr:
            j=a['ref'];need(type(j)is int and j<0 and set(a)=={'ref','tool','arguments','observation'})
            o=autos[j];need(a['tool']==o['tool'] and wire(a['arguments'])==wire(o['arguments']) and a['observation']==o['observation'])
            old=j in seen;v[11 if old else 10]+=len(json.dumps(a['observation'],ensure_ascii=False))-2;v[13 if old else 12]+=1
        v[9]=len(INTRO+MARK+buf)-v[10]-v[11]
    else:need(MARK not in f)
    if PROM in f:
        f,ck=cut(f,PROM);i,a=cut(ck,MENU);need(H(PROM+i+MENU)==rules['menu'] and isinstance(json.loads(a),list));v[8]=len(PROM+ck)
    if state:
        need(state.startswith(STATE));pre,post=cut(f,state);v[4]=len(state)
    else:
        need(STATE not in f);pre,post=('' ,f)
        if f.startswith(PROG):pre,post=f,''
    if pre:
        need(pre.startswith(PROG) and pre.count(PROG)==1 and (pre.endswith('normal submission requirements.') or pre.endswith('choosing the next action.')));v[7]=len(pre)
    if post:
        matches=[]
        for m,length,sha in rules['general']:
            if m in post:
                need(post.count(m)==1);j=post.index(m)
                if H(post[j:j+length])==sha:matches.append(length)
        need(len(matches)==1);v[5]=matches[0];v[6]=len(post)-v[5]
    need(all(x>=0 for x in v) and sum(v[1:12])==len(p));return v
def term(tr,r):
    try:
        st=tr['steps'];s=st[-1];v=r['predictions'];need(r['status']=='accept' and tr['stop_reason']=='submit' and isinstance(v,list)and v)
        need([i for i,z in enumerate(st,1) if z['action_type']=='submit' and not z.get('error')]==[len(st)])
        need(s['action_name']=='Submit' and s['step_id']==len(st))
        for a in (json.loads(tr['final_answer']),s['action_input'],json.loads(s['final_answer'])):need(wire(a['top_3_predictions'])==wire(v))
        return True
    except (ValueError,TypeError,KeyError,IndexError):return False
def arm_rows(arm,blob,plan,case,model,rules):
    # 'forward_process' is the frozen existing observer; no new archive loaders or paths.
    import forward_process as f
    f._arm(blob,arm,plan,case,model)  # source/plan binding, verified response step/prompt and complete auto-prefix binding.
    tr,q,r=blob['trace'],blob['requests'],blob['result'];st=tr['steps'];need(0<len(st)==len(q)<=200)
    ids=[a.get('response_id') for a in q];need(all(type(z)is str and 0<len(z)<=512 for z in ids) and len(set(ids))==len(ids))
    from scope_contrast import frame as scope_frame
    good=term(tr,r);rows=[];seen=set();native={z['step_id']:(z['action_name'],z['action_input'],z.get('observation'),z.get('error')) for z in st if z['action_type']=='tool'};frames=r.get('online_evidence',{}).get('frames',[]);obs=blob.get('observations',[])
    for i,(a,s) in enumerate(zip(q,st),1):
        need(i==s['step_id']==a['round'] and a['text']==s['raw_model_output'] and type(a['text'])is str)
        act=s['action_type']
        if act=='submit':act='submit_rejected' if s.get('error') else 'terminal_submit' if i==len(st) and good else 'unknown'
        if act not in ACTIONS:act='other'
        p=a['prompt'];v=[len(p)]+[None]*(len(C)-1);auto={};state=''
        if arm==ARMS[1]:
            frame=frames[i-1];pre=frame['prefix'];need(type(pre)is int and 0<=pre<=len(obs))
            auto={o['step']:o for o in obs[:pre] if o['step']<0};state=frame.get('projection')
        try:v=sections(p,arm,state,auto,seen,rules)
        except (ValueError,TypeError,KeyError,IndexError,RecursionError):pass
        # Non-additive subset of native_history_chars. Reuse the established literal, per-Step scope/parameter matcher.
        native_raw=unbound=None
        try:
            z={j:(o['tool'],o['arguments'],o['observation'],o.get('error')) for j,o in auto.items()}
            visible,uncertain=scope_frame(p,native,z,i)
            native_raw=sum(len(native[j][2]) for j in visible if j>0);unbound=sum(j>0 for j in uncertain)
        except (ValueError,KeyError,TypeError,SyntaxError,RecursionError):pass
        seen.update(auto);rows.append([i,act,*usage(a.get('usage'),s),*v,native_raw,unbound])
    return rows
def release(src,limit=11000,cap=24):
    """Per-arm fixed schema. If too large keep prefix+last; incomplete/unavailable is never zero."""
    need(type(limit)is int and limit>0 and type(cap)is int and 0<=cap<=200);pair={}
    for arm in ARMS:
        v=src.get(arm)
        try:
            need(type(v)is list and 0<len(v)<=200)
            for i,x in enumerate(v,1):
                need(type(x)is list and len(x)==len(COL) and type(x[0])is int and x[0]==i and x[1] in ACTIONS and all(z is None or num(z)is not None for z in x[2:]))
                p,c,t,r,k=x[2:7];sizes=x[7:21]
                need(None in (p,c,t) or p+c==t);need(None in (r,c) or r<=c);need(None in (k,p) or k<=p)
                need(x[1]!='terminal_submit' or i==len(v))
                need(sizes[0] is not None and (all(z is None for z in sizes[1:]) or all(z is not None for z in sizes) and sum(sizes[1:12])==sizes[0]))
                nr=x[-2];need(nr is None or sizes[2] is None or nr<=sizes[2])
            pair[arm]=v
        except (TypeError,ValueError):pair[arm]=None
    for n in range(cap,-1,-1):
        out={'source':'worker_sdk_response','schema':'numeric_cost_v1','settled_conservative_debit':None,'columns':COL,'arms':{}}
        for arm,v in pair.items():
            if v is None:out['arms'][arm]={'state':'unavailable','count':None,'omitted':None,'rows':[]};continue
            rows=v if len(v)<=n else v[:n-1]+[v[-1]] if n else []
            out['arms'][arm]={'state':'available','count':len(v),'omitted':len(v)-len(rows),'rows':rows}
        if len(wire(out).encode())<=limit:return out
    return None
