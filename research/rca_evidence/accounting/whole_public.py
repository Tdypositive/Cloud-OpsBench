"""New whole-incident observer only. Numeric, closed schema; no model-provided strings or stable IDs."""
import base64,json
TAG='anonymous-whole-incident-paired-v1'
SEL='517b6b637e63248cc4595cbe3b78fc8227e1ed4282deabfd0a4b7af794b14c86'
CASES=('boutique/codedefect/56','boutique/infrastructure/6','boutique/service/42','boutique/codedefect/20')
ARMS=('native_baseline','native_cdea')
ACT=('other','tool','internal','invalid','failed_submit','terminal_submit','unverified_submit')
TOOLS=('other','SelectSymptom','Submit','ReuseObservation','CheckNodeServiceStatus','CheckServiceConnectivity','DescribeResource','GetAlerts','GetAppYAML','GetClusterConfiguration','GetErrorLogs','GetRecentLogs','GetResources','GetServiceDependencies','GetSourceCode','ListCodeFiles')
MODES=('unknown','not_applicable','initial','monitor','material_offer','conditional_offer','pause_unchanged')
FLAGS=(None,False,True)
# Each canonical binary row is just bounded unsigned integers (None is zero). Numbers are 1-offset.
# turn order is positional, not an untrusted sequence number. T derived only from a verified full P+C=T record.
WIDTH=(3,5,11,11,2,3,2,10,10,10,10,32,32,32,32)
AUTO=(8,5,11,11,2,2)
def need(b):
    if not b:raise ValueError("invalid anonymous observation")
def dump(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def enabled(w):
    p=w.get('registration_provenance') or {};s=w.get('study') or {};rows=s.get('assignments') or []
    if p.get('prospective_observer')!=TAG or p.get('whole_incident_selection')!=SEL or len(rows)!=1:return False
    case=rows[0].get('case')
    if case not in CASES:return False
    n=CASES.index(case);a=ARMS if n%2==0 else ARMS[::-1]
    return tuple(rows[0].get('arms',()))==a and w.get('kind')=='native' and s.get('stateful_cdea') is True and s.get('model')=='qwen3.8-flash' and all(s.get('arm_flags',{}).get(t,{}).get('asrs') is False for t in ARMS)
def pack(width,rows):
    out=bytearray();unit=(sum(width)+7)//8
    for row in rows:
        v=0
        for n,w in zip(row,width,strict=True):
            x=0 if n is None else n+1
            need(type(n)is int or n is None);need(0<=x<1<<w and (n is None or n>=0));v=(v<<w)|x
        out.extend(v.to_bytes(unit,'big'))
    return base64.b64encode(out).decode('ascii')
def unpack(width,s,cap):
    need(type(s)is str and len(s)<=16000);raw=base64.b64decode(s,validate=True);unit=(sum(width)+7)//8
    need(len(raw)%unit==0 and len(raw)//unit<=cap);a=[]
    for i in range(0,len(raw),unit):
        v=int.from_bytes(raw[i:i+unit],'big');xs=[]
        for n in width[::-1]:
            x=v&((1<<n)-1);xs.append(None if not x else x-1);v>>=n
        need(not v);a.append(xs[::-1])
    need(pack(width,a)==s);return a
def integer(x,max_,null=False):return x is None and null or type(x)is int and 0<=x<=max_
def flags(x):return integer(x,1,True)
def valid_rows(rows,autos,arm):
    need(0<len(rows)<=200 and len(autos)<=200)
    for ix,r in enumerate(rows,1):
        need(type(r)is list and len(r)==len(WIDTH));ac,t,v,receipt,pr,mo,ret,*rest=r
        need(integer(ac,6) and integer(t,15) and integer(v,2000,True) and v!=0 and integer(receipt,2000,True) and receipt!=0 and (receipt is None or ret==1) and flags(pr) and integer(mo,6) and integer(ret,2))
        need(not(ac in (4,5,6) and t!=2) and not(ac==5 and ix!=len(rows)))
        need(not(ac!=1 and ret!=0));need(arm!=0 or mo==1 and all(z is None for z in rest[:4]))
        need(all(integer(z,1000,True) for z in rest[:4]));p,c,rr,k=rest[4:]
        need((p is None)==(c is None) and all(integer(z,2147483647,True) for z in (p,c,rr,k)))
        need(p is not None and p+c<=2147483647 and (rr is None or rr<=c) and (k is None or k<=p) or p is None and rr is None and k is None)
    if arm==0:need(not autos)
    last=0
    for a in autos:
        need(type(a)is list and len(a)==len(AUTO));i,t,v,receipt,vis,ret=a
        need(type(i)is int and last<=i<=len(rows) and i>0 and integer(t,15) and integer(v,2000,True) and v!=0 and integer(receipt,2000,True) and receipt!=0 and (receipt is None or ret==1) and flags(vis) and integer(ret,2));last=i
def blank():return {'schema':'whole_incident_v1','arms':[None,None]}
def validate(obj,states=None):
    need(type(obj)is dict and set(obj)=={'schema','arms'} and obj['schema']=='whole_incident_v1' and type(obj['arms'])is list and len(obj['arms'])==2)
    need(len(dump(obj))+20<=16384)
    for arm,b in enumerate(obj['arms']):
        if b is None:continue
        if states is not None:need(states[ARMS[arm]]=='completed')
        need(type(b)is dict and set(b)=={'rows','auto','encoding','chars','usage','coverage'})
        enc=b['encoding'];need(enc in ('rows','numeric_pack_v1'))
        rows=b['rows'] if enc=='rows' else unpack(WIDTH,b['rows'],200)
        auto=b['auto'] if enc=='rows' else unpack(AUTO,b['auto'],200)
        need(type(rows)is list and type(auto)is list);valid_rows(rows,auto,arm)
        v,cov=totals(rows);need(type(b['usage'])is list and len(b['usage'])==5 and all(integer(x,200*2147483647,True) for x in b['usage']) and b['usage']==v)
        need(type(b['coverage'])is list and len(b['coverage'])==3 and all(integer(x,200) for x in b['coverage']) and b['coverage']==cov)
        ch=b['chars']
        if ch is not None:
            need(type(ch)is list and len(ch)==len(rows))
            for vv in ch:need(type(vv)is list and len(vv)==14 and all(integer(x,24<<20,True) for x in vv) and vv[0] is not None and (any(x is None for x in vv[1:12]) or sum(vv[1:12])==vv[0]))
    return True
def totals(rows):
    vs=[[r[-4],r[-3],None if r[-4] is None else r[-4]+r[-3],r[-2],r[-1]] for r in rows]
    co=[sum(r[i] is not None for r in vs) for i in (0,3,4)]
    out=[sum(r[i] for r in vs) if all(r[i] is not None for r in vs) else None for i in range(5)]
    return out,co
def fit(obj):
    if len(dump(obj))+20<=16384:validate(obj);return obj
    for b in obj['arms']:
        if b:b['rows']=pack(WIDTH,b['rows']);b['auto']=pack(AUTO,b['auto']);b['encoding']='numeric_pack_v1'
    if len(dump(obj))+20>16384:
        for b in obj['arms']:
            if b:b['chars']=None
    validate(obj);return obj
