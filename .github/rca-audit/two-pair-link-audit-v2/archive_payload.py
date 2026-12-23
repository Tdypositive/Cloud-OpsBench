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
LIMIT=15500  # reserve <=500 B for separate v2 binding status fields under the unchanged 16000 B public ceiling
PUBLIC_LIMIT=16000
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
            lines=raw.splitlines();ck(len(lines)==n and all(line.strip() for line in lines),'record_count_unverified')
            b[k]=[one(parse(line)) for line in lines]
        else:b[k]=one(parse(raw))
    ck(len(b['trace']['steps'])==n==len(b['requests']),'record_count_unverified');ck(term(b['trace'],b['result']),'terminal_unverified')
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
def _verify_core(obj,row):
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
    if len(wire(obj).encode())<=LIMIT:_verify_core(obj,row);return obj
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
    keep(lo);_verify_core(new,row);return new
SUBJECTS={
    1:(51287012194,'boutique/codedefect/27','c0335f4af1521c6704240d4ad97c69bb8caab7d11b3bcbf83e787e1dbc888fb5',(15,13)),
    2:(51289984856,'boutique/infrastructure/22','e9792ae0a03d6f64fe27097d47ffd02e5385bea570717620ccca4be24261489e',(7,9))}
OK_CODES=('verified_exact','verified_native_edge_trim')
NO_CODES=('missing_members','record_count_unverified','terminal_unverified','worker_record_unverified','subject_model_unverified',
          'request_order_unverified','prompt_binding_unverified','provider_status_unverified','response_id_unverified','duplicate_response_id',
          'response_text_unverified','process_unverified','joint_meter_unverified','publication_unverified')
REASONS=('missing_required_block','input_not_valid_object','non_object_or_tail','model_runner_error','unknown','not_invalid')
class Boundary(Exception):
    def __init__(self,code):self.code=code
def ck(v,code):
    if not v:raise Boundary(code)
def subject(row):
    i=row['ordinal'];need(type(i)is int and i in SUBJECTS and type(row['run'])is int and
        (row['run'],row['case'],row['science_plan'],tuple(row['expected_calls']))==SUBJECTS[i])
    return i
def key_view(blob,arm,case,plan):
    from request_cost import H
    r=blob['result'];e=blob['execution'];tr=blob['trace']
    ck(e.get('arm')==arm and e.get('plan_id')==plan and e.get('fixture') is False and e.get('asrs') is False and
        e.get('cdea') is (arm==ARMS[1]) and r.get('asrs') is False and r.get('cdea') is (arm==ARMS[1]) and
        r.get('case')==case and tr.get('case_id')==case.rsplit('/',1)[-1] and tr['metadata'].get('model_name')==MODEL,'subject_model_unverified')
    rq=blob['requests'];st=tr['steps'];ck(len(rq)==len(st)==r.get('model_calls'),'record_count_unverified')
    ids=set();checked=[];trim=0
    for i,(q,t) in enumerate(zip(rq,st,strict=True),1):
        ck(type(q.get('round')) is type(t.get('step_id')) is int and q['round']==t['step_id']==i,'request_order_unverified')
        ck(q.get('model')==MODEL and q.get('status')=='received','provider_status_unverified')
        prm=q.get('prompt');ck(type(prm)is str and prm==t.get('prompt') and H(prm)==q.get('prompt_sha256'),'prompt_binding_unverified')
        rid=q.get('response_id');ck(type(rid)is str and len(rid)==64,'response_id_unverified')
        ck(rid not in ids,'duplicate_response_id');ids.add(rid)
        raw,seen=q.get('text'),t.get('raw_model_output')
        ck(type(raw)is type(seen)is str,'response_text_unverified')
        if arm==ARMS[0]:
            # Match exactly native llm.ModelRunner._extract_text. Do NOT normalize a trace, a prompt,
            # a tool request/receipt, CDEA, a missing response or any differences inside the string.
            ck(bool(seen) and raw.strip()==seen,'response_text_unverified');trim+=int(raw!=seen)
            checked.append(dict(q,text=seen))  # independent view; never changes authenticated worker bytes.
        else:
            ck(raw==seen,'response_text_unverified');checked.append(q)
    return dict(blob,requests=checked,_audit_bound_trim=trim),('verified_native_edge_trim' if trim else 'verified_exact')
def reason(step):
    # Classify ONLY the recorded frozen harness error. Never read/print/interpolate its suffix or model-generated content.
    if step.get('action_type')!='invalid':return 'not_invalid'
    e=step.get('error')
    if type(e)is not str:return 'unknown'
    if e=='Expected exactly one Action and Action Input block':return 'missing_required_block'
    if e=='Action Input must be one JSON object with no trailing text':return 'non_object_or_tail'
    if e.startswith('Action Input is not a valid object: ') and len(e)>len('Action Input is not a valid object: '):return 'input_not_valid_object'
    if e.startswith('ModelRunner error: ') and len(e)>len('ModelRunner error: '):return 'model_runner_error'
    return 'unknown'
def finish(core,row,status,bs):
    reasons=[] if subject(row)==1 else [[i,reason(bs[ARMS[1]]['trace']['steps'][i-1]) if core['process']['arms'][ARMS[1]] is not None else 'unknown'] for i in (7,8)]
    base=bs.get(ARMS[0]) if core['process']['arms'][ARMS[0]] is not None else None
    nums=None if base is None else [len(base['requests'])-base['_audit_bound_trim'],base['_audit_bound_trim']]
    out=dict(core,audit_binding_v2=status,baseline_comparison_counts=nums,registered_invalid_reasons=reasons)
    validate_payload(out,row);return out
def validate_payload(obj,row):
    pos=subject(row);need(type(obj)is dict and len(wire(obj).encode())<=PUBLIC_LIMIT)
    st=obj['audit_binding_v2'];reasons=obj['registered_invalid_reasons']
    need(type(st)is dict and set(st)==set(ARMS))
    core={k:v for k,v in obj.items() if k not in ('audit_binding_v2','baseline_comparison_counts','registered_invalid_reasons')}
    _verify_core(core,row)
    for a in ARMS:
        code=st[a];present=core['process']['arms'][a] is not None
        need(code in (OK_CODES if present else NO_CODES) and (code!='verified_native_edge_trim' or a==ARMS[0]))
    nums=obj['baseline_comparison_counts']
    if st[ARMS[0]] not in OK_CODES:need(nums is None)
    else:need(type(nums)is list and len(nums)==2 and all(type(x)is int and x>=0 for x in nums) and sum(nums)==expected(row)[ARMS[0]] and (nums[1]>0)==(st[ARMS[0]]=='verified_native_edge_trim'))
    if pos==1:need(reasons==[] and type(reasons)is list)
    else:
        need(type(reasons)is list and len(reasons)==2);r=core['process']['arms'][ARMS[1]]
        for i,z in zip((7,8),reasons,strict=True):
            need(type(z)is list and len(z)==2 and type(z[0])is int and z[0]==i and z[1] in REASONS)
            if r is None:need(z[1]=='unknown')
            else:need((z[1]=='not_invalid')==(r[i-1][1]!='invalid'))
    return True
def read_payload(row,selected):
    subject(row);n=expected(row);case,plan=row['case'],row['science_plan']
    allow={(a,f) for a in ARMS for f in (BASE if a==ARMS[0] else {**BASE,**EXTRA})}
    need(type(selected)is dict and set(selected)<=allow and all(type(x)is bytes for x in selected.values()) and sum(map(len,selected.values()))<=96<<20)
    blobs={};status={}
    for a in ARMS:
        try:
            ck(all(k in selected for k in allow if k[0]==a),'missing_members')
            b=project_arm(a,selected,n[a])
            blobs[a],status[a]=key_view(b,a,case,plan)
        except Boundary as reject:status[a]=reject.code
        except ERR:status[a]='worker_record_unverified'
    def calc(bb):
        return {'process':pair(bb,plan,case,MODEL),'cost':collect(TAG,case,{(case,a):'completed' for a in bb},
                    {(case,a):v for a,v in bb.items()},plan,MODEL,RULES,LIMIT)}
    out=calc(blobs);kept={}
    for a,b in blobs.items():
        if out['process']['arms'][a] is None:status[a]='process_unverified'
        elif out['cost']['arms'][a]['state']!='available' or out['cost']['arms'][a]['omitted']!=0:status[a]='joint_meter_unverified'
        else:kept[a]=b
    if len(kept)!=len(blobs):out=calc(kept)
    try:return finish(bounded_public(out,row),row,status,kept)
    except ERR:pass
    # Old full-arm joint criterion preserved; do not publish a plausible process with mismatched accounting.
    for a in sorted(kept,key=lambda a:len(wire(out['process']['arms'][a]))+len(wire(out['cost']['arms'][a]))):
        try:
            one=bounded_public(calc({a:kept[a]}),row)
            if one['process']['arms'][a] is not None:
                states={k:('publication_unverified' if k!=a and k in kept else v) for k,v in status.items()}
                return finish(one,row,states,{a:kept[a]})
        except ERR:continue
    blank=calc({});return finish(blank,row,{k:('publication_unverified' if k in kept else v) for k,v in status.items()},{})
