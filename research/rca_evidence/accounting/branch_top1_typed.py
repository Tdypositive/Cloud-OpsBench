"""New registered one-arm or pair projection of the existing official metrics only."""
ARMS={'native_baseline','native_cdea'}
NAMES=('CA','FA','JRA')
def missing(public):
    out={}
    for arm,data in public.get('arms',{}).items():
        if arm not in ARMS:continue
        j=data.get('official_correct') if data.get('planned')==data.get('official_scored')==1 else None
        out[arm]=dict(CA=None,FA=None,JRA=j if type(j)is int and j in (0,1) else None)
    return out

def validated(value,public):
    out=missing(public)
    try:
        n=public['planned_diagnoses'];arms=set(out)
        if not (n==2 and public['planned_pairs']==1 and arms==ARMS or n==1 and public['planned_pairs']==0 and arms=={'native_cdea'}):return out
        if type(value)is not dict or set(value)!=arms:return out
        for arm in arms:
            d=value[arm];j=out[arm]['JRA']
            if type(d)is dict and set(d)==set(NAMES) and j is not None and all(type(d[k])is int and d[k] in (0,1) for k in NAMES) and d['JRA']==j==(d['CA']&d['FA']):out[arm]={k:d[k] for k in NAMES}
    except (ValueError,TypeError,KeyError):pass
    return out

def from_result(plan,result,public):
    try:
        one,=plan['assignments'];arms=set(one['arms']);n=len(one['arms'])
        if not (n==2 and arms==ARMS or n==1 and arms=={'native_cdea'}):return missing(public)
        v={};seen=set()
        for row in result['per_case_metrics']:
            a=row['arm'];m=row['metrics']
            if a not in arms or a in seen or row['case']!=one['case']:return missing(public)
            seen.add(a)
            if all(type(m.get(k)) in (int,float) and m[k] in (0,1) for k in NAMES):v[a]={k:int(m[k]) for k in NAMES}
        for a in arms:v.setdefault(a,{})
        return validated(v,public)
    except (ValueError,TypeError,KeyError,IndexError):return missing(public)
