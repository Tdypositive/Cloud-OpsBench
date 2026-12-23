"""Prospective post-worker-only adapter. No filesystem, SDK, guard, fallback billing code, or scheduler."""
from request_cost import ARMS,ACTIONS,COL,H,need,num,arm_rows,release,wire
TAG="anonymous-current-request-cost-v3"

def project_fields(kind,raw,base):
    """Only inside existing isolated child, on fd-verified new arm files (existing projection first)."""
    if kind=='trace':
        for s,x in zip(base['steps'],raw['steps'],strict=True):
            for k in ('input_tokens','output_tokens'):
                if k in x:s[k]=x[k] if type(x[k]) is int else None
    elif kind=='result' and base['cdea']:
        for s,x in zip(base['online_evidence']['frames'],raw['online_evidence']['frames'],strict=True):
            a=x.get('projection');s['projection']=a if isinstance(a,str) and len(a)<=250000 else None
            mode=x.get('mode');s['mode']=mode if mode in ('initial','monitor','material_offer','conditional_offer','pause_unchanged') else None
            flag=x.get('synthesis_handoff');s['synthesis_handoff']=flag if type(flag)is bool else None
    elif kind=='requests':
        i=raw.get('response_id');base['response_id']=H(i) if type(i)is str and 0<len(i)<=512 else None
        v=raw.get('usage') or {};v=v if type(v)is dict else {}
        # Permit only known numeric-like input fields; even arbitrary extra provider strings/keys stay in private raw source.
        def n(x):return x if type(x) is int else None
        b={k:n(v.get(k)) for k in ('prompt_tokens','completion_tokens','total_tokens')}
        for k,j in (('completion_tokens_details','reasoning_tokens'),('prompt_tokens_details','cached_tokens')):
            d=v.get(k);b[k]={j:n(d.get(j))} if type(d)is dict else None
        base['usage']=b
    return base

def collect(tag,case,states,blobs,plan,model,rules,limit):
    if tag!=TAG: return None  # Old/absent/unknown opt-in: no work or extra export.
    rows={}
    for arm in ARMS:
        if states.get((case,arm))!='completed':continue
        try:rows[arm]=arm_rows(arm,blobs[case,arm],plan,case,model,rules)
        except (TypeError,ValueError,KeyError,IndexError,RecursionError,OverflowError,AttributeError):pass
    return release(rows,limit=limit)

def validate(obj,completed,limit):
    """Fresh-parent public boundary: never accept extra fields/strings even from an isolated child."""
    need(type(obj)is dict and set(obj)=={'source','schema','settled_conservative_debit','columns','arms'})
    need(obj['source']=='worker_sdk_response' and obj['schema']=='numeric_cost_v1' and obj['settled_conservative_debit'] is None)
    need(tuple(obj['columns'])==COL and set(obj['arms'])==set(ARMS) and len(wire(obj).encode())<=limit)
    for arm in ARMS:
        r=obj['arms'][arm];need(type(r)is dict and set(r)=={'state','count','omitted','rows'} and type(r['rows'])is list)
        v=r['rows'];n=r['count'];m=r['omitted']
        if r['state']=='unavailable':need(n is None and m is None and v==[]);continue
        need(r['state']=='available' and completed.get(arm) is True and type(n)is int and 1<=n<=200 and num(m) is not None and len(v)+m==n and len(v)<=24)
        ids=list(range(1,len(v)+1)) if not m else (list(range(1,len(v)))+[n] if v else [])
        for i,row in zip(ids,v,strict=True):
            need(type(row)is list and len(row)==len(COL) and type(row[0])is int and row[0]==i and row[1] in ACTIONS and all(x is None or num(x)is not None for x in row[2:]))
            need(row[1]!='terminal_submit' or i==n)
            p,c,t,th,k=row[2:7];sizes=row[7:21]
            need(None in (p,c,t) or p+c==t);need(None in (c,th) or th<=c);need(None in (p,k) or k<=p)
            need(sizes[0] is not None and (all(z is None for z in sizes[1:]) or all(z is not None for z in sizes) and sum(sizes[1:12])==sizes[0]))
            need(row[-2] is None or sizes[2] is None or row[-2]<=sizes[2])
    return True
