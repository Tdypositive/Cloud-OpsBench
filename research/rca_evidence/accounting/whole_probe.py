"""Prospective only. Pure worker-record projection; no filesystem, model, guard, score, archive or outcome selection."""
import whole_public as pub
from request_cost import arm_rows,wire,H
from step_route import pair,alias
from forward_process import canon
R={'protocol':'7aefc58fe304c4dfedbc7ed3c0dffc286b5a38c231c2e4a3c03c066e80a46e1a','menu':'53729252878af3da136f3639863a6c94cb65c1b52b58d93c1fdbaf3cee87c450','general':[['\n\n## CDEA mechanism-oriented evidence use\n',704,'98f03db95ae0ada03f8c0c362ce93c204e98e79de25b2781d8b2695ce6302747'],['\n\n## CDEA evidence comparison guidance\n',1726,'b009cf809c1f75707e12367d7134fc8becbc4bb6e6b8aac0720f9e25a9a950f7']]}
ERR=(ValueError,TypeError,KeyError,IndexError,OverflowError,RecursionError,AttributeError,SyntaxError)
def bind(b,arm,plan,case,model):
    e=b['execution'];r=b['result'];ss=b['trace']['steps'];qq=b['requests'];pub.need(len(ss)==len(qq)==r['model_calls'] and 0<len(ss)<=200)
    pub.need(e['plan_id']==plan and e['arm']==arm and r['case']==case and e['fixture'] is False and e['asrs'] is r['asrs'] is False)
    out=[];ids=set()
    for i,(s,q) in enumerate(zip(ss,qq,strict=True),1):
        rid=q.get('response_id');text=q.get('text');pr=q.get('prompt')
        pub.need(type(rid)is str and 0<len(rid)<=512 and rid not in ids);ids.add(rid)
        pub.need(q['model']==model and q['status']=='received' and type(q['round'])is type(s['step_id'])is int and q['round']==s['step_id']==i and type(pr)is str and pr==s['prompt'] and H(pr)==q['prompt_sha256'])
        pub.need(type(text)is str and (arm!='native_baseline' or bool(text.strip())) and type(s['raw_model_output'])is str and (text.strip() if arm=='native_baseline' else text)==s['raw_model_output'])
        out.append(dict(q,text=s['raw_model_output']))
    return dict(b,requests=out)
def flag(v):return int(v) if type(v)is bool else None
def ret(v):return 0 if v[0]=='not_tool' else 2 if v[0] in ('no_payload','tool_error') else 1 if v[0]!='unknown' else 0
def summarize(plan,case,states,blobs,model):
    public=pub.blank();bb={}
    for arm in pub.ARMS:
        if states.get((case,arm))=='completed':
            try:bb[arm]=bind(blobs[case,arm],arm,plan,case,model)
            except ERR:pass
    proc=pair(bb,plan,case,model) # IDs are temporary, allocated in one shared two-arm domain for this incident only
    receipt_aliases={}
    def eid(tool,args,body,err):
        if tool not in pub.TOOLS[1:] or type(args)is not dict or err or type(body)is not str or not body.strip():return None
        return alias(receipt_aliases,(tool,wire(args),H(body)))
    for ai,arm in enumerate(pub.ARMS):
        try:
            b=bb[arm];rr=proc['arms'][arm];cost=arm_rows(arm,b,plan,case,model,R);pub.need(type(rr)is list and len(cost)==len(rr))
            rows=[];autos=[];chars=[];prev=0
            for j,(a,c) in enumerate(zip(rr,cost,strict=True),1):
                pub.need(a[0]==c[0]==j);act=a[1];co={'failed_submit':'submit_rejected','unverified_submit':'unknown'}.get(act,act);pub.need(co==c[1])
                p,cc,tt,r,k=c[2:7]
                if None in (p,cc,tt) or p+cc!=tt:p=cc=r=k=None
                d=[None]*4;st=b['trace']['steps'][j-1];native_eid=eid(st['action_name'],st.get('action_input'),st.get('observation'),st.get('error')) if ret(a[6])==1 and act=='tool' else None
                if ai:
                    prefix=b['result']['online_evidence']['frames'][j-1]['prefix'];eff=b['result']['online_evidence']['state']['A'][prev:prefix]
                    # Zero means all recorded receipts expose a typed list; a missing list is unknown, not zero.
                    if all(type(z.get('effect',{}).get('attributed'))is list for z in eff):
                        d=[sum(z[2]==ax for z in a[11]) for ax in 'BMLX'];d=[n if n<=1000 else None for n in d]
                    org={o['step']:o for o in b['observations'][prev:prefix] if o['step']<0}
                    for o in a[10]:
                        raw=org[o[0]];ex=eid(raw['tool'],raw['arguments'],raw['observation'],raw.get('error')) if ret(o[3])==1 and raw['status']=='observed' else None
                        autos.append([j,pub.TOOLS.index(o[1]),o[2],ex,flag(o[4]),ret(o[3])])
                    prev=prefix
                rows.append([pub.ACT.index(act),pub.TOOLS.index(a[2]),a[4],native_eid,flag(a[7]),pub.MODES.index(a[8]) if a[8] in pub.MODES else 0,ret(a[6]),*d,p,cc,r,k])
                chars.append(c[7:21])
            # Trailing receipt not accounted for by any SDK prefix must not silently become an absence.
            if ai:pub.need(not any(x['step']<0 for x in b['observations'][prev:]))
            pub.valid_rows(rows,autos,ai);u,v=pub.totals(rows)
            public['arms'][ai]=dict(rows=rows,auto=autos,encoding='rows',chars=chars,usage=u,coverage=v)
        except ERR:pass
    return pub.fit(public)
