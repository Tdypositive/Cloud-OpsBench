"""Pinned, read-only science and private snapshot contracts. No model/finance transport."""
import hashlib,json,os,sys,stat
from pathlib import Path
from rq1_profile import *
from git_api import strict as unpack,gid
ROLES=ROLE;ROOT=Path(__file__).resolve().parent
def need(x,unused=''):return require(x)
canonical=canon
def raw_bytes(x):return json.dumps(x,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def sha(z):return hashlib.sha256(z).hexdigest()
def bind(study,r):require(r in ROLE);return dig([study['public_id'],CASE,r])
def registry_digest(reg):
    from tools.cloudops import render_tools_description
    return dig({'physical_order':[(k,str(v.description),v.args_schema.model_json_schema() if v.args_schema else None) for k,v in reg.items()],'native_prompt':sha(render_tools_description(reg).encode())})
def verify_source(source,closure):
    m=unpack((ROOT/'MANIFEST.json').read_bytes());require(dig(m)==closure)
    keys=set(m)|{'research/rca_evidence/rq1_release/MANIFEST.json'}
    require({p.relative_to(source).as_posix() for p in source.rglob('*') if p.is_file()}==keys)
    for k,(h,n,s) in m.items():
        p=source/k;require(not p.is_symlink() and source in p.resolve().parents);b=p.read_bytes();require(len(b)==n and sha(b)==s and gid('blob',b)==h)
    return True
def check_loaded(source):
    m=unpack((ROOT/'MANIFEST.json').read_bytes())
    for name,mod in list(sys.modules.items()):
        file=getattr(mod,'__file__',None)
        if file and (name=='_rq1_native_main' or name.startswith('research.rca_evidence.kc_v4_dev.') or name.split('.')[0] in {'branch_ledger','branch_preflight','branch_guard','branch_opening','branch_failure_stage','github_branch_store','overnight_budget','runtime','harness','tools','evaluation','evaluation_utils'}):
            p=Path(file).resolve();require(source in p.parents and p.relative_to(source).as_posix() in m)
def snapshot_rows(case):
    observed={}
    for p in case.rglob('*'):
        s=p.lstat();require(not stat.S_ISLNK(s.st_mode))
        if p.is_dir():continue
        require(stat.S_ISREG(s.st_mode));observed[p.relative_to(case).as_posix()]=(s.st_size,sha(p.read_bytes()))
    return observed
def check_snapshot(case,rows):
    require(same(snapshot_rows(case),rows));return True
def private_bundle(api,source,dir,s):
    from route_metadata import scan,label_chain,frozen_registry_route,DATA,LABEL,N
    from delayed_source import _Route
    import input_snapshot
    from episode import native_at
    require(not dir.exists());loc,leaves,indices=scan(api.tree,DATA,CAPTURE,CASE,N);cat,name=loc
    leaf=label_chain(api.tree,LABEL,loc,leaves,indices)
    # Do not do a label-body read: size and ID are from the same authenticated leaf row.
    label=api.entry(LABEL,'boutique/'+cat+'/'+name+'/milestone.json');require(label[0]=='100644' and label[1]==leaf)
    route=_Route(CASE,CAPTURE,INPUT,name,frozen_registry_route(cat)=='V2',leaf,label[2],RULE)
    # Neutral worker path. Category/name and score leaf stay only in the private trusted route; never in worker argv.
    snap=(source/'agents/cloudops_skill_agent/tools/snapshot.py').read_bytes();z,sealed=input_snapshot.attest(snap,api.tree,api.blob,dir)
    require(z['input_manifest_sha256']==INPUT)
    meta=unpack((dir/'metadata.json').read_bytes());m={k:meta[k] for k in ('namespace','query') if k in meta}
    # Original run_case accesses ONLY these two fields. Do not pass other source metadata into the worker.
    (dir/'metadata.json').write_bytes(canon(m))
    fs={k:[(dir/k).stat().st_size,sha((dir/k).read_bytes())] for k in sealed['regular']}
    for k in fs:(dir/k).chmod(0o400)
    for q in sorted([dir]+[p for p in dir.rglob('*') if p.is_dir()],reverse=True):q.chmod(0o500)
    require(check_snapshot(dir,fs));n=native_at(source);reg=n.build_tool_registry(n.create_k8s_tools(str(dir),system=n.TOOL_SYSTEM['boutique'],fault_category=cat))
    rr=registry_digest(reg);require(rr==('ecefb01686a2cec8a8e97ddc5a5441811923dd359364774cc47e1ec39830ca7d' if route.is_v2 else '2c7d5111c122d20625a1355292f8cd109c7f60d3b10b52f748a26bf13aa61395'))
    private=dict(s,public_id=dig(s),private_snapshot=fs,registry=rr,namespace=str(m.get('namespace') or n.DEFAULT_NAMESPACE['boutique']))
    return dir,private,route,sealed

def science_lane(s):
    allowed={'case':CASE,'capture':s['capture'],'public_id':s['public_id'],'registry':s['registry'],'namespace':s['namespace'],'snapshot_receipt':dig(s['private_snapshot']),'limits':{k:s['limits'][k] for k in ('tools','models')}}
    require(allowed['limits']=={'tools':200,'models':200} and hexid(allowed['public_id'],64));return allowed
def verify_lane(s):
    require(set(s)=={'case','capture','public_id','registry','namespace','snapshot_receipt','limits'} and s['case']==CASE and all(hexid(s[k],64) for k in ('public_id','registry','snapshot_receipt')) and s['capture']==CAPTURE and same(s['limits'],{'tools':200,'models':200}));return s
def native_registry_selector(reg):
    # Only reconstruct the original *observable* registered tool schema. Not the actual hidden category string.
    require(reg in ('ecefb01686a2cec8a8e97ddc5a5441811923dd359364774cc47e1ec39830ca7d','2c7d5111c122d20625a1355292f8cd109c7f60d3b10b52f748a26bf13aa61395'));return 'CODE-DEFECT' if reg.startswith('ecefb016') else None
