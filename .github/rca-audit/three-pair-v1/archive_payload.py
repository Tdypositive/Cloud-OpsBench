"""Pure retrospective projection of already-authorized, externally authenticated current-three inputs. No acquisition."""
import json
from branch_process_child import parse,project
from request_cost import ARMS,term,wire,need
from request_cost_bridge import project_fields,TAG,collect,validate as check_cost
from step_route import pair
from step_public import validate as check_steps
import scope_contrast,forward_process,declared_evidence,request_cost
MODEL='qwen3.8-flash'
# Public frozen scientific prompt grammar, identical to checked-in rules.json (verified offline).
RULES={'protocol':'7aefc58fe304c4dfedbc7ed3c0dffc286b5a38c231c2e4a3c03c066e80a46e1a','menu':'53729252878af3da136f3639863a6c94cb65c1b52b58d93c1fdbaf3cee87c450','general':[['\n\n## CDEA mechanism-oriented evidence use\n',704,'98f03db95ae0ada03f8c0c362ce93c204e98e79de25b2781d8b2695ce6302747'],['\n\n## CDEA evidence comparison guidance\n',1726,'b009cf809c1f75707e12367d7134fc8becbc4bb6e6b8aac0720f9e25a9a950f7']]}
BASE={'trace.json':'trace','result.json':'result','execution.json':'execution','model.jsonl':'requests'}
EXTRA={'ledger.json':'ledger','observations.json':'observations','advice.json':'advice'}
ERR=(ValueError,TypeError,KeyError,IndexError,RecursionError,OverflowError,AttributeError,SyntaxError)
LIMIT=16000
def preload():
    # No lazy file reads; importing this module loads its four frozen helpers and yaml. Confirm constrained loader version.
    import yaml,ast,re
    need(yaml.__version__=='6.0.3' and scope_contrast.yaml is yaml)
    # Python's first unicode codec lookup may otherwise open an encoding module after the sandbox is active.
    for codec in ('utf8','utf-8-sig','utf-16','utf-32'):''.encode(codec)
    return True
def expected(row):
    n=row['expected_calls'];need(type(n)is list and len(n)==2 and all(type(x)is int and 0<x<=24 for x in n));return dict(zip(ARMS,n,strict=True))
def project_arm(arm,selected,n):
    files=BASE if arm==ARMS[0] else {**BASE,**EXTRA}
    b={}
    for name,k in files.items():
        raw=selected[arm,name];need(type(raw)is bytes and 0<len(raw)<=24<<20)
        def one(x):return project_fields(k,x,project(k,x,True))
        if k=='requests':
            # Limited trusted count; no blank records, CR trailing allowed for JSONL whitespace.
            lines=raw.splitlines();need(len(lines)==n and all(line.strip() for line in lines))
            b[k]=[one(parse(line)) for line in lines]
        else:b[k]=one(parse(raw))
    need(len(b['trace']['steps'])==n==len(b['requests']) and term(b['trace'],b['result']))
    return b
COVER='candidate_detail_coverage'
def validate_core(obj,row,byte_limit):
    n=expected(row);need(type(obj)is dict and set(obj)=={'process','cost'} and len(wire(obj).encode())<=byte_limit)
    check_steps(obj['process'],n,byte_limit);avail={a:obj['process']['arms'][a] is not None for a in ARMS}
    check_cost(obj['cost'],avail,byte_limit)
    for a in ARMS:
        c=obj['cost']['arms'][a];need((c['state']=='available')==avail[a])
        if not avail[a]:continue
        p=obj['process']['arms'][a];need(c['count']==len(c['rows'])==len(p)==n[a] and c['omitted']==0 and p[-1][1]==c['rows'][-1][1]=='terminal_submit')
        for rr,cc in zip(p,c['rows'],strict=True):
            act={'failed_submit':'submit_rejected','unverified_submit':'unknown'}.get(rr[1],rr[1]);need(cc[1]==act)
    return True
def validate_payload(obj,row):
    # Outer/secret-free publisher ALWAYS passes the unchanged 16,000-byte cap.
    if type(obj)is dict and set(obj)=={'process','cost'}:return validate_core(obj,row,LIMIT)
    need(type(obj)is dict and set(obj)=={'process','cost',COVER} and len(wire(obj).encode())<=LIMIT)
    validate_core({k:obj[k] for k in ('process','cost')},row,LIMIT)
    rows=obj['process']['arms'][ARMS[1]];notes=obj[COVER]
    need(type(rows)is list and type(notes)is list and len(rows)==len(notes));omitted=0
    per_turn=max(len(r[11]) for r in rows)
    for i,(a,r) in enumerate(zip(notes,rows,strict=True),1):
        # [request_id, total eligible observed deltas before display truncation, B, M, L, X].
        # All counts describe verified extracted deltas only, not unobserved evidence or true changes.
        need(type(a)is list and len(a)==6 and type(a[0])is int and a[0]==i and
             all(type(v)is int and 0<=v<=500 for v in a[1:]) and sum(a[2:])==a[1])
        present=r[11];need(len(present)==min(per_turn,a[1]) and
            all(sum(z[2]==k for z in present)<=v for k,v in zip('BMLX',a[2:],strict=True)))
        omitted+=a[1]-len(present)
    need(omitted>0)
    return True
def bounded_public(obj,row):
    if len(wire(obj).encode())<=LIMIT:validate_payload(obj,row);return obj
    # Validate EVERY original sanitized field before counting/removing detail. Internal private parsing
    # only; neither larger byte bound nor any original free text is ever admitted to the outward channel.
    validate_core(obj,row,1<<20)
    cdea=obj['process']['arms'][ARMS[1]];need(cdea is not None)
    original=[r[11] for r in cdea];rows=[list(r) for r in cdea]
    notes=[[j,len(z),*(sum(v[2]==k for v in z) for k in 'BMLX')] for j,z in enumerate(original,1)]
    new=dict(obj,process=dict(obj['process'],arms=dict(obj['process']['arms'],native_cdea=rows)),candidate_detail_coverage=notes)
    def keep(k):
        for r,z in zip(rows,original,strict=True):r[11]=z[:k]
    lo,hi=0,max(map(len,original),default=0);keep(0);need(len(wire(new).encode())<=LIMIT)
    while lo<hi:
        mid=(lo+hi+1)//2;keep(mid)
        if len(wire(new).encode())<=LIMIT:lo=mid
        else:hi=mid-1
    keep(lo);validate_payload(new,row);return new
def read_payload(row,selected):
    """row is outer independently pinned policy metadata; never trust a row discovered inside an archive."""
    n=expected(row);case,plan=row['case'],row['science_plan']
    allow={(a,f) for a in ARMS for f in (BASE if a==ARMS[0] else {**BASE,**EXTRA})}
    need(type(selected)is dict and set(selected)<=allow and all(type(x)is bytes for x in selected.values()) and sum(map(len,selected.values()))<=96<<20)
    blobs={}
    for a in ARMS:
        try:blobs[a]=project_arm(a,selected,n[a])
        except ERR:pass
    def calc(bb):
        cost=collect(TAG,case,{(case,a):'completed' for a in bb},{(case,a):v for a,v in bb.items()},plan,MODEL,RULES,LIMIT)
        proc=pair(bb,plan,case,MODEL)
        return {'process':proc,'cost':cost}
    out=calc(blobs)
    # Presentation must either expose ALL requested rows of an arm with a verified final Submit or mark it unavailable.
    kept={a:b for a,b in blobs.items() if out['cost']['arms'][a]['state']=='available' and out['cost']['arms'][a]['omitted']==0 and out['process']['arms'][a] is not None}
    if len(kept)!=len(blobs):out=calc(kept)
    try:return bounded_public(out,row)
    except ERR:pass
    # A malformed or oversize arm must not erase another valid arm. No prefix/banner substitutes for a full trace.
    for a in sorted(kept,key=lambda a:len(wire(out['process']['arms'][a]))+len(wire(out['cost']['arms'][a]))):
        try:
            one=bounded_public(calc({a:kept[a]}),row)
            if one['process']['arms'][a] is not None:return one
        except ERR:continue
    blank=calc({});validate_payload(blank,row);return blank
