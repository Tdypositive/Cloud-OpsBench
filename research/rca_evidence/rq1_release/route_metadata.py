"""Versioned one-case, directory-index-only source binding. No model, funding, file-content API or labels."""
import hashlib,json,os,re,sys,tempfile
from pathlib import Path
BASE='2ef0b781d25b2163bbc45c7ffc053d09b8c7515c';BASEROOT='42f49f5b9198cb881f119cd925ebe48f36ad824d'
BR='research/rca-evidence-validation-2026-12-14';REPO='Tdypositive/Cloud-OpsBench'
WF='.github/workflows/rq1-one-capture-source-route-recheck.yml';MARK='.github/rq1-one-capture-source-route-recheck/request.json'
DATA='05374aec478145dadc1ca97db8dbb5b1335c6e03';LABEL='8ed07209857ff3db3756b6407272128e9c00980d'
CASE='2ddb6980270336d0ea21';CAP='cd56ba9af64934ac3c13256ec12fec6a31ddd64b';N=550;AUX_LIMIT=64;PREVIOUS='51927973917'
INPUT='ecd2e61691dd443ad820932364880691a5e2b20377ec92e0a5794951e24527c0';IRUN='51816279527'
RULE='ae67abb880414c842abbd1d6bef38629c02639d75a9d0a9a8468a4e476a02178'
PINS={'.github/workflows/rq1-one-capture-source-route.yml':('100644','d55b2645cc8877ed67e368550f700fc10c8b079d'),'.github/rq1-one-capture-source-route/request.json':('100644','034ac00c473331c23e3896ffefca21de07f61735'),'benchmark':('040000',DATA),'process-label':('040000',LABEL),'agents/cloudops_skill_agent':('040000','05145558db04ae478da622583e0617d95ae3e5af'),'agents/cloudops_skill_agent/tools/cloudops.py':('100644','a71674b94bf7da28d583d551e72a2b5821519a50'),'agents/cloudops_skill_agent/evaluation.py':('100644','50e8af6f3b8d1df2cc3066e3aed356cd2cd8297b'),'agents/cloudops_skill_agent/evaluation_utils':('040000','fd3ab5d82dc31b8d22c4149aaee1eb60bfa44129')}
class Denied(Exception):pass
STAGES=frozenset(('BOOTSTRAP','ISOLATION','RELEASE_CONTROL','METADATA_SERVICE','SOURCE_POLICY','WORKER_CHANNEL','FINALIZATION'))
class StageStop(Denied):
    def __init__(self,code):self.code=code if code in STAGES else 'BOOTSTRAP'
def stage(code,fn,*args,**kw):
    try:return fn(*args,**kw)
    except StageStop:raise
    except BaseException:raise StageStop(code) from None
def fail_line(e):
    # Never format e, repr(e), change output by candidate values, or emit exception text.
    k=e.code if type(e)is StageStop and type(e.code)is str and e.code in STAGES else 'BOOTSTRAP'
    return 'SOURCE_ROUTE_NOT_ATTESTED '+k

def need(x):
    if not x:raise Denied()
def canon(x):return (json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()
def strict(z):
    def pairs(ps):
        d={}
        for k,v in ps:need(k not in d);d[k]=v
        return d
    def bad(_):raise Denied()
    return json.loads(z,object_pairs_hook=pairs,parse_constant=bad)
def oid(s):return type(s)is str and re.fullmatch('[0-9a-f]{40}',s) is not None
def gid(t,b):return hashlib.sha1(t.encode()+b' '+str(len(b)).encode()+b'\0'+b).hexdigest()
def _tree(v,h,limit=1024):
    need(oid(h) and v['sha']==h and v['truncated'] is False and type(v['tree'])is list and len(v['tree'])<=limit)
    out={};raw=[]
    for x in v['tree']:
        n,m,k,t=x['path'],x['mode'],x['sha'],x['type'];need(type(n)is str and n not in {'','.','..'} and n not in out and '/' not in n and '\0' not in n and oid(k) and (m,t) in {('100644','blob'),('100755','blob'),('120000','blob'),('040000','tree'),('160000','commit')})
        b=n.encode();raw.append((b+(b'/' if t=='tree' else b''),m.lstrip('0').encode()+b' '+b+b'\0'+bytes.fromhex(k)));out[n]=(m,k,x.get('size'))
    need(gid('tree',b''.join(x for _,x in sorted(raw)))==h);return out
def sub(items,n):
    q=items.get(n);need(q is not None and q[0]=='040000');return q[1]
def scan(get,data,cap,case,total):
    """Allowed DATA area only: root -> boutique -> category indexes; no index leaf is ever requested."""
    need(type(total)is int and 0<total<=550)
    root=_tree(get(data),data,32);s=sub(root,'boutique');need(s not in (cap,LABEL,data))
    categories=_tree(get(s),s,48);cats=[];reserved={s,data,LABEL,cap}
    for k,row in categories.items():
        if row[0]!='040000':continue # regular metadata sibling; not fetched
        need(re.fullmatch('[A-Za-z][A-Za-z0-9_-]{0,63}',k) and row[1] not in reserved)
        reserved.add(row[1]);cats.append((k,row[1]))
    need(0<len(cats)<=32);ncase=0;aux=0;matches=[];leaves=set()
    indices={h for _,h in cats}|{s,data,LABEL}
    for k,h in sorted(cats):
        need(h not in leaves and ncase+aux <= total+AUX_LIMIT)
        # Git's official ls-tree -rd enumerates directories, not other files, and retains
        # only third-level digit names. An aux row is visible only in its parent's index;
        # no aux or case row is ever traversed. Do not require a category to contribute a case.
        idx=_tree(get(h),h,(total-ncase)+(AUX_LIMIT-aux))
        for n,(mode,child,_) in idx.items():
            qualified=(mode=='040000' and n.isdigit())
            if qualified and not n.isascii():
                # Non-ASCII digit spellings vary with Git core.quotePath. No unstated
                # historical quoting setting may change which token is in this fixed frame.
                raise Denied()
            if not qualified:
                need(aux<AUX_LIMIT);aux+=1
                if mode=='040000':
                    need(child not in indices);leaves.add(child)
                continue
            need(ncase<total and child not in indices);ncase+=1;leaves.add(child)
            if child==cap:matches.append((k,n))
    need(ncase==total and len(matches)==1)
    cat,n=matches[0];p='boutique/'+cat+'/'+n
    # One forward check, after UNIQUE tree equality across the full fixed scope. Never test candidate hashes.
    need(hashlib.sha256(p.encode()).hexdigest()[:20]==case)
    return (cat,n),leaves,indices
def label_chain(get,label,loc,leaves,indices):
    """Only label collection -> boutique -> matched category -> matched case directory. Never a blob."""
    cat,n=loc;forbidden=leaves|(indices-{label});h=label;seen=set()
    for key in ('boutique',cat,n):
        need(h not in forbidden and h not in seen);seen.add(h);h=sub(_tree(get(h),h,1024),key)
    need(h not in forbidden and h not in seen);row=_tree(get(h),h,192).get('milestone.json')
    need(row and row[0]=='100644' and type(row[2])is int and 0<row[2]<=2_000_000)
    return row[1] # private, never emitted; the immutable label collection root commits to this object.
def frozen_registry_route(cat):
    # Frozen cloudops.py (pinned above), Boutique branch. This private value cannot be printed or hashed alone.
    return 'V2' if (cat or '').strip().lower() in {'codedefect','code_defect','code-defect'} else 'V1'
