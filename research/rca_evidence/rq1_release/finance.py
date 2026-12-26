"""Trusted finance lane only: no case, label, provider or registration here. Call only inside single workflow."""
import contextlib,json,os
from pathlib import Path
from rq1_profile import *
from git_api import gid
from finance_view import view,git
from smart_https import _read_registered
def _record(api,base,head,mode):
    p=api.meta('commits',head);require([v['sha'] for v in p['parents']]==[base]);home=HOME
    marker=home+('live-request.json' if mode=='live' else 'preflight-request.json');req=api.doc(p['tree']['sha'],marker);pid=req['plan']
    require(hexid(pid,64) and hexid(req.get('approval_sha256'),64) and same(req,{'schema':2,'mode':mode,'parent':base,'owner':OWNER,'plan':pid,'approval_sha256':req['approval_sha256']}))
    root=api.meta('commits',base)['tree']['sha'];ap=home+'approvals/'+pid+'.json';pp=home+'plans/'+pid+'.json';aa=api.doc(root,ap)
    require(dig(aa)==req['approval_sha256'] and aa['owner']==OWNER and aa['plan']==pid)
    act=api.doc(root,home+'activation.json');rec=act['authorized_plans'][pid]
    require(rec['profile']==DOMAIN and rec['authority']=='specific-owner-grant' and hexid(rec['reviewed_authority_ref'],64))
    sc=api.doc(root,home+'rq1-owner-grants/'+rec['reviewed_authority_ref']+'.json');plan=api.doc(root,pp)
    return req,root,marker,aa,rec,sc,plan
def finance(api,event,env,mode,closure,source_dir,*,native_read=_read_registered):
    require(mode in ('offline','live') and env['GITHUB_REPOSITORY']==REPO and env['GITHUB_REF']=='refs/heads/'+OWNER and str(env['GITHUB_ACTOR_ID'])=='150166460' and env['GITHUB_RUN_ATTEMPT']=='1')
    head=env['GITHUB_SHA'];base=event['before'];require(hexid(head,40) and hexid(base,40) and event['after']==head and event['ref']==env['GITHUB_REF'] and event.get('forced') is False and event.get('deleted') is False and api.current()==head)
    req,root,marker,gr,rec,scope,outer=_record(api,base,head,mode)
    s=validate_registration(req['plan'],outer,gr,rec,scope,closure)
    api.technical_pass(s['source']) # platform receipt before any journal/opening or science data
    from runtime_contract import verify_source,check_loaded
    verify_source(source_dir,closure);check_loaded(source_dir)
    from branch_preflight import preflight
    from branch_ledger import validation_basis,fold,digest,paths,TARGET
    require(TARGET==OWNER)
    # Registration must be an immediate child of the frozen source; no discovery of unrelated history.
    reg=base;free=None
    if mode=='live':
        free=api.original_free(base,req['plan'],dig(gr));prev=api.meta('commits',base)['parents'];require(len(prev)==1);reg=prev[0]['sha']
    require([x['sha'] for x in api.meta('commits',reg)['parents']]==[s['source']])
    exact_registration(api,reg,s['source'],req['plan'],rec['reviewed_authority_ref'],source_dir,closure)
    allowed=frozenset([s['source'],reg,base,head]);hh=api.meta('commits',head)['tree']['sha']
    allowed_bodies={marker,HOME+'activation.json',HOME+'opening.json',HOME+'journal.json',HOME+'plans/'+req['plan']+'.json',HOME+'approvals/'+req['plan']+'.json'}
    def read(kind,h,path=None):
        require(hexid(h,40))
        if kind=='commit':return native_read(h,allowed)
        if kind=='tree':
            from route_metadata import _tree
            rows=_tree(api.tree(h),h);z=sorted((k.encode()+(b'/' if m=='040000' else b''),m.lstrip('0').encode()+b' '+k.encode()+b'\0'+bytes.fromhex(v)) for k,(m,v,n) in rows.items());return b''.join(v for _,v in z)
        require(kind=='blob' and path in allowed_bodies);m,k,n=api.entry(hh if path==marker else root,path);require(k==h and m=='100644');return api.blob(h,n)
    require(api.entry(root,HOME+'journal.json')[1]==J)
    ctx={'repo':REPO,'branch':OWNER,'actor':'150166460','attempt':'1'}
    with view(event=event,context=ctx,plan=req['plan'],approval=dig(gr),source=s['source'],reviewed_authority=rec['reviewed_authority_ref'],journal_blob=J,read=read) as db:
        cwd=Path.cwd();saved=os.environ.copy()
        try:
            from finance_view import env as safeenv
            os.environ.clear();os.environ.update(safeenv(db));os.chdir(db)
            n=preflight(REPO,env['GITHUB_REF'],'1','150166460',head,event)
            require(n['status']==('approved-live' if mode=='live' else 'offline-preflight') and n['plan']==req['plan'] and n['approval']==dig(gr) and n['provider_calls']==0 and n['writes']==0)
            def private(name):return json.loads(git(db,['show',base+':'+HOME+name]))
            ac=private('activation.json');cut=private('opening.json');journal=private('journal.json')
            require(digest(cut)==ac['opening_sha256']);_,previous=validation_basis(cut,ac.get('validation_cap_qualification'),ac.get('validation_accounting_policy'));b=fold(journal,cut,OWNER,ac['opening_sha256']);used=previous+b['new_debit']
            require(b['open_new']>=RESERVE and 30000000-used>=CAP)
        finally:os.chdir(cwd);os.environ.clear();os.environ.update(saved)
    require(api.current()==head)
    return dict(status=n['status'],head=head,free_run=free,scope=scope,outer=outer,grant=gr,study=s,occupied=used,remaining=30000000-used,retained=b['open_new'])
def primary_run(api,env):
    rid=env['GITHUB_RUN_ID'];require(rid.isascii() and rid.isdigit())
    u=api._get('/actions/runs/'+rid,250_000)
    require(str(u['id'])==rid and u['head_sha']==env['GITHUB_SHA'] and u['event']=='push' and u['head_branch']==OWNER and u['run_attempt']==1 and u['status']=='in_progress' and u['path']=='.github/workflows/rca-branch-accounting-v2.yml' and u['repository']['full_name']==REPO and str(u['actor']['id'])=='150166460')
def exact_registration(api,reg,source,pid,ownerref,source_dir,closure):
    from route_metadata import _tree
    s=api.meta('commits',source)['tree']['sha'];r=api.meta('commits',reg)['tree']['sha']
    files=__import__('git_api').strict((Path(__file__).resolve().parent/'MANIFEST.json').read_bytes())
    require(dig(files)==closure)
    for k,(h,n,full) in files.items():require(api.entry(s,k)==('100644',h,n))
    require(api.entry(s,'research/rca_evidence/rq1_release/MANIFEST.json')[1]==__import__('git_api').gid('blob',(Path(__file__).resolve().parent/'MANIFEST.json').read_bytes()))
    paths={HOME+'activation.json',HOME+'plans/'+pid+'.json',HOME+'approvals/'+pid+'.json',HOME+'rq1-owner-grants/'+ownerref+'.json'};seen=set()
    def diff(old,new,prefix):
        a=_tree(api.tree(old),old) if old else {};b=_tree(api.tree(new),new)
        for k in set(a)|set(b):
            u,v=a.get(k),b.get(k);p=prefix+k
            if u==v:continue
            if p in paths:
                require(v and v[0]=='100644' and (u is None or (p==HOME+'activation.json' and u[0]=='100644')));seen.add(p)
            elif any(x.startswith(p+'/') for x in paths):
                require(v and v[0]=='040000' and (u is None or u[0]=='040000'));diff(u[1] if u else None,v[1],p+'/')
            else:raise Denied('unexpected registration difference')
    diff(s,r,'');require(seen==paths)
    old=api.doc(s,HOME+'activation.json');new=api.doc(r,HOME+'activation.json')
    require(pid not in old['authorized_plans'] and pid in new['authorized_plans'])
    keep=dict(new);records=dict(new['authorized_plans']);del records[pid];keep['authorized_plans']=records;require(same(keep,old))
