"""Single-capture input-only attestor. No network, labels, model, ledger, credentials or repository search here.
A separately approved broker may supply exact Git objects, never an archive. Only the final fixed-shape receipt leaves the custodian.
"""
import contextlib,hashlib,io,json,re,os,tempfile
from pathlib import Path
from types import ModuleType
SNP=('1607e3dcaa9bb4b3ba0d059a74c0538d40d6a8e0','9a1178a2e49c2154a7595e219c549edb6870b0896eb0989d53cd5ef38d70f06b')
TOKEN='2ddb6980270336d0ea21'
SELECTED='71370bc9ad58ec3d0690e734c1d32953036bc55728b8db7cf933b89348f62b9b'
PROOF='16f1b6751c82732a972a2f1dc107d030d7e02b2f65a6240b5d8f8ddeef60973d'
CAPTURE='cd56ba9af64934ac3c13256ec12fec6a31ddd64b'
CODE='ce6c1eb1b2545a2f54f98d9f19660004d3060ee3'
FIXED={'metadata.json':('f98d50b4bab678b26fcd89a7bc00ea35b03245d6',252),'tool_cache.json':('d2f6a8e4bb2b07e3a43dbc5297440185354cabb9',324382),'raw_data/logs.json':('14c34489b97e409ac923f224189e1b946529fc57',534816)}
class Denied(Exception):pass
def need(x):
    if not x:raise Denied()
def gid(t,b):return hashlib.sha1(t.encode()+b' '+str(len(b)).encode()+b'\0'+b).hexdigest()
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(o):return (json.dumps(o,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False)+'\n').encode()
def oid(s):return type(s)is str and re.fullmatch(r'[0-9a-f]{40}',s) is not None
def component(s):return type(s)is str and s not in {'.','..'} and re.fullmatch(r'[A-Za-z0-9_.-]{1,240}',s) is not None
def strict(z):
    def pairs(p):
        d={}
        for k,v in p:need(k not in d);d[k]=v
        return d
    return json.loads(z,object_pairs_hook=pairs,parse_constant=lambda _:(lambda:(_ for _ in ()).throw(Denied()))())
def scan_fixed(base,rows,native):
    for k in rows:
        d=strict((base/k).read_bytes())
        if k=='metadata.json':need(type(d)is dict and all(type(d.get(i))in (str,type(None)) for i in ('namespace','query')))
        if k=='tool_cache.json':need(type(d)is dict)
    env=native.KubernetesTools(str(base),system='boutique');need(type(env.tool_cache)is dict)
    return env
def native_module(b):
    need(type(b)is bytes and gid('blob',b)==SNP[0] and sha(b)==SNP[1]);m=ModuleType('_frozen_native_snapshot');exec(compile(b,'<checked native source>','exec'),m.__dict__);return m
def _tree(obj,k):
    need(oid(k) and obj.get('sha')==k and obj.get('truncated') is False and type(obj.get('tree'))is list and len(obj['tree'])<=5000)
    names={};body=[]
    for x in obj['tree']:
        n,mode,h,typ=x['path'],x['mode'],x['sha'],x['type']
        need(type(n)is str and n and n not in names and n not in {'.','..'} and '/' not in n and '\0' not in n and oid(h) and (mode,typ) in {('040000','tree'),('100644','blob'),('100755','blob'),('120000','blob'),('160000','commit')})
        names[n]=(mode,h,x.get('size'))
        nm=n.encode();body.append((nm+(b'/' if typ=='tree' else b''),mode.lstrip('0').encode()+b' '+nm+b'\0'+bytes.fromhex(h)))
    need(gid('tree',b''.join(v for _,v in sorted(body)))==k)
    return names
class Boundary:
    def __init__(self,root,get_tree,get_blob):
        self.root,self.gt,self.gb=root,get_tree,get_blob;self.trees={};self.files={};self.spent=0
    def lookup(self,path):
        parts=path.split('/');need(0<len(parts)<=32 and all(component(p) for p in parts));tree=self.root
        for i,p in enumerate(parts):
            need(len(self.trees)<=1024);entries=self.trees.get(tree)
            if entries is None:entries=self.trees[tree]=_tree(self.gt(tree),tree)
            if p not in entries:return None
            mode,oid,n=entries[p]
            if i==len(parts)-1:return mode,oid,n
            need(mode=='040000');tree=oid
    def blob(self,path,row):
        mode,h,n=row;need(mode in ('100644','100755') and type(n)is int and 0<=n<=4_000_000)
        if h not in self.files:
            need(len(self.files)<512 and self.spent+n<=24_000_000);self.spent+=n
            data=self.gb(h,n);need(type(data)is bytes and len(data)==n and gid('blob',data)==h);self.files[h]=data
        data=self.files[h];need(len(data)==n);return data
def names_for(native,env):
    listed_state={}
    wanted={}
    for app in sorted(native.BOUTIQUE_CODE_SERVICES):
        listing,_=env._get_code_file_listing(app)
        if listing is None:listed_state[app]='unrecorded';continue
        need(isinstance(listing,dict) and isinstance(listing.get('files'),list) and len(listing['files'])<=512)
        # Only native-selected names count; never crawl the source tree or enumerate its payloads.
        items=listing['files'];need(all(type(ent)is dict and type(ent.get('path'))is str and ent['path'] for ent in items))
        xs={ent['path'] for ent in items};need(len(xs)==len(items))
        listed_state[app]=sorted(xs)
        for x in xs:
            need(len(x)<=800 and all(component(part) for part in x.split('/')) and x==os.path.normpath(x));wanted['code/'+app+'/'+x]=(app,x)
    need(len(wanted)<=512)
    return wanted,listed_state

def _run(root,code,fixed,source,get_tree,get_blob,public_context,destination):
    # Static snapshot source (not case data) is checked before invoking either broker method.
    native=native_module(source);api=Boundary(root,get_tree,get_blob)
    rows={p:api.lookup(p) for p in fixed};need(all(rows[p]==('100644',*fixed[p]) for p in fixed))
    need(api.lookup('code')==('040000',code,None))
    manifest={};missing={};listed_state={}
    with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
        base=Path(destination);base.mkdir(mode=0o700,exist_ok=False)
        for p,row in rows.items():
            data=api.blob(p,row);dest=base/p;dest.parent.mkdir(exist_ok=True,parents=True);dest.write_bytes(data)
            manifest[p]=[*row,sha(data)]
        env=scan_fixed(base,rows,native)
        wanted,listed_state=names_for(native,env)
        # Match the already qualified intake's two independent official native membership tests.
        checked=set()
        for app in sorted(native.BOUTIQUE_CODE_SERVICES):
            txt=env.ListCodeFiles(app)
            if txt==f"Error: Code file list for '{app}' is not recorded.":continue
            d=strict(txt);need(isinstance(d,dict) and type(d.get('files'))is list)
            for e in d['files']:
                n=e['path'];k='code/'+app+'/'+n;need(k not in checked and k in wanted and env.GetSourceCode(app,n)==f"Error: Source file '{n}' for '{app}' is not found in this case.");checked.add(k)
        need(checked==set(wanted));planned={p:api.lookup(p) for p in wanted}
        sizes={row[1]:row[2] for row in [*rows.values(),*planned.values()] if row is not None}
        need(all(row is None or row[0] in ('100644','100755') and type(row[2]) is int and 0<=row[2]<=4_000_000 for row in planned.values()) and len(sizes)<=512 and sum(sizes.values())<=24_000_000)
        for p in sorted(wanted):
            app,name=wanted[p];row=planned[p]
            if row is None:
                need(env.GetSourceCode(app,name)==f"Error: Source file '{name}' for '{app}' is not found in this case.");missing[p]='listed-absent';continue
            # Non-regular or symlink paths never cause fallback reads; unsupported shape stops whole attestation.
            z=api.blob(p,row);dest=base/p;dest.parent.mkdir(exist_ok=True,parents=True);dest.write_bytes(z)
            actual=env.GetSourceCode(app,name)
            try:
                with io.TextIOWrapper(io.BytesIO(z),encoding='utf-8',newline=None) as f:value=f.read()
                need(actual==value);interpretation='returned-text'
            except UnicodeDecodeError:
                need(actual==f"Error: Source file '{name}' for '{app}' is not valid UTF-8 text.");interpretation='native-nonutf8-error'
            manifest[p]=[*row,sha(z),interpretation]
    # No field, filename, source, tool return, logs, examples, labels, raw category, or candidate stats leave the worker.
    sealed={'domain':'rq1-single-native-input-committed-v1','scope':public_context,'regular':manifest,'listed':listed_state,'absent':missing}
    result={'status':'INPUT_CHECKED_PROFILE_PENDING','input_manifest_sha256':sha(canon(sealed)),'registry_profile':None,'private_truth_commitment':None,'provider_calls':0}
    return result,sealed
def attest(source,get_tree,get_blob,destination):
    # Sole non-fixture caller surface; pins do not come from event payload, user input, or the remote case.
    return _run(CAPTURE,CODE,FIXED,source,get_tree,get_blob,[TOKEN,CAPTURE,SELECTED,PROOF,SNP[0]],destination)
