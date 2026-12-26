"""Local source-only RQ1/repo-delayed-v1. No URL, search, reverse lookup, provider, funding or CLI.
Private locators enter from a separately authorized custodian; this module does not discover one.
No label-body capability is accepted during resolution. Source-version pin is NOT a truth-content seal.
"""
from dataclasses import dataclass
import hashlib,json,re,os,tempfile
from pathlib import Path
REPO='Tdypositive/Cloud-OpsBench'
RELEASE='533ee1ec605cefc2c4dcc23e5f16b21477af3287'
RULE='ae67abb880414c842abbd1d6bef38629c02639d75a9d0a9a8468a4e476a02178'
CASE='2ddb6980270336d0ea21';CAPTURE='cd56ba9af64934ac3c13256ec12fec6a31ddd64b'
INPUT='ecd2e61691dd443ad820932364880691a5e2b20377ec92e0a5794951e24527c0'
DATA='05374aec478145dadc1ca97db8dbb5b1335c6e03';LABELS='8ed07209857ff3db3756b6407272128e9c00980d'
ROLES=('A0','K0','KC-parent')
class Denied(ValueError):pass
def need(b):
    if not b:raise Denied('unqualified delayed evaluation')
def canonical(x):return (json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()
def hashdoc(x):return hashlib.sha256(canonical(x)).hexdigest()
def git(t,b):return hashlib.sha1(t.encode()+b' '+str(len(b)).encode()+b'\0'+b).hexdigest()
def hexoid(h,n=40):return type(h)is str and re.fullmatch('[0-9a-f]{%d}'%n,h) is not None
def tree(lookup,h):
    need(hexoid(h));v=lookup(h);need(v['sha']==h and v['truncated'] is False and isinstance(v['tree'],list) and len(v['tree'])<=4096)
    r={};pack=[]
    for x in v['tree']:
        n=x['path'];m=x['mode'];s=x['sha'];t=x['type'];need(type(n)is str and n and '/' not in n and '\0' not in n and n not in ('.','..') and n not in r and hexoid(s) and (m,t) in (('040000','tree'),('100644','blob'),('100755','blob'),('120000','blob'),('160000','commit')))
        r[n]=(m,s,x.get('size'));b=n.encode();pack.append((b+(b'/' if m=='040000' else b''),m.lstrip('0').encode()+b' '+b+b'\0'+bytes.fromhex(s)))
    need(git('tree',b''.join(z for _,z in sorted(pack)))==h);return r
def step(lookup,h,n,mode):
    r=tree(lookup,h).get(n);need(r is not None and r[0]==mode);return r
@dataclass(frozen=True,repr=False)
class _Route:
    case:str;capture:str;inputs:str;case_dir:str;is_v2:bool;source_blob:str;length:int;rule:str
    def public_receipt(self):return {'status':'OFFICIAL_SOURCE_ROUTE_BOUND','source_rule':self.rule,'case':self.case,'input_manifest':self.inputs}
class Resolver:
    def __init__(self):self.used=False
    def once(self,private_witness,get_tree,official_is_code_category):
        # These pins are compiled in, not sent by a diagnostic process. No fallback to scanning.
        return self._once(private_witness,get_tree,official_is_code_category,CASE,CAPTURE,INPUT,DATA,LABELS,RULE)
    def _once(self,w,get_tree,official_is_code_category,case,capture,inputs,data,labels,rule):
        need(not self.used);self.used=True
        need(type(w)is str and 0<len(w)<160);parts=w.split('/');need(len(parts)==3);sys,k,n=parts
        need(sys=='boutique' and re.fullmatch('[a-zA-Z0-9_-]{1,64}',k) and re.fullmatch('[0-9]{1,12}',n))
        # Exactly one already-supplied administrator witness checked forward, never reverse from pseudonym.
        need(hashlib.sha256(w.encode()).hexdigest()[:20]==case)
        b=step(get_tree,data,sys,'040000')[1];a=step(get_tree,b,k,'040000')[1];need(step(get_tree,a,n,'040000')[1]==capture)
        d=step(get_tree,labels,sys,'040000')[1];e=step(get_tree,d,k,'040000')[1];f=step(get_tree,e,n,'040000')[1];_,blob,size=step(get_tree,f,'milestone.json','100644')
        need(type(size)is int and 0<size<=2_000_000);v2=official_is_code_category(k);need(type(v2)is bool)
        return _Route(case,capture,inputs,n,v2,blob,size,rule)
class DelayedScorer:
    """Post-barrier source reader only. Gates/adapters are trusted; production has not been enrolled."""
    def __init__(self,trusted_route,*,expected_batch,expected_run):
        need(type(trusted_route)is _Route and hexoid(expected_batch,64) and type(expected_run)is str and expected_run.isdigit())
        self.route=trusted_route;self.batch=expected_batch;self.run=expected_run;self.consumed=False
    def score(self,closed,official,parser,body):
        route=self.route
        # closed is privileged supervisor custody; cannot originate from a case, dashboard or worker.
        # Caller must additionally authenticate run, frozen source, authorisation and seal across isolation.
        need(not self.consumed and closed.closed is True and tuple(closed.order)==ROLES and closed.case==route.case and closed.capture==route.capture and closed.input_manifest==route.inputs and closed.source_rule==route.rule)
        need(set(closed.rows)==set(ROLES) and set(closed.procs)==set(closed.mirrors)==set(closed.reaped) and len(set(closed.reaped.values()))==len(closed.reaped))
        rows=json.loads(canonical(closed.rows));reaped=dict(closed.reaped);procs=dict(closed.procs);mirrors=dict(closed.mirrors)
        for role,row in rows.items():
            state=row['status'];need(state in ('unstarted','complete','invalid_or_not_submitted','interrupted','capped_before_send'))
            need((state!='unstarted')==(role in procs))
            if role in closed.procs:
                p=procs[role];th=mirrors[role];need(type(reaped[role])is int and p.pid==reaped[role] and p.poll() is not None and ((th is None and state=="interrupted") or (th is not None and not th.is_alive())))
            if state=='complete':need(row['native_submit_accepted'] is True and row['stop']=='submit' and procs[role].returncode==0)
        ends={r:("never-created" if t is None else "reaped") for r,t in mirrors.items()};need(ends==closed.mirror_ends and closed.batch==self.batch and closed.run==self.run and closed.seal==hashdoc([closed.batch,closed.run,closed.source_rule,closed.case,closed.capture,closed.input_manifest,list(ROLES),rows,reaped,ends]))
        self.consumed=True
        def good(x):return type(x)is str and bool(x.strip())
        pred={};grades={r:None for r in ROLES}
        for role,row in rows.items():
            if row['status']!='complete':continue
            p,_=official.extract_final_answer_payload({'final_answer':row['answer']})
            if not isinstance(p,dict) or parser.validate_submit_payload(p) is not None:continue
            top=p.get('top_3_predictions');need(isinstance(top,list) and bool(top))
            if all(good(top[0].get(x)) for x in ('fault_object','root_cause')):pred[role]=top
        if not pred:return grades
        # At most one actual body acquisition, after all worker/mirror termination and terminal output seal.
        try:
            z=body(route.source_blob,route.length);need(type(z)is bytes and len(z)==route.length and git('blob',z)==route.source_blob)
            with tempfile.TemporaryDirectory(prefix='delayed-scoring-private-') as tmp:
                p=Path(tmp)/route.case_dir;p.mkdir(mode=0o700);(p/'milestone.json').write_bytes(z)
                gt=official.load_ground_truth(Path(tmp),route.case_dir)
            if isinstance(gt,dict) and all(good(gt.get(x)) for x in ('fault_object','root_cause')):
                for role,top in pred.items():grades[role]=official.prediction_scores(top,gt)
        except Exception:return {r:None for r in ROLES} # unavailable/invalid source -> null, no exception details, never try another object
        return grades
