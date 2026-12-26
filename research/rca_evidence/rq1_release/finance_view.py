"""Private local projection for the *existing* preflight. No checkout, refs, network, provider or launcher.
read(kind, oid, path) is a trusted immutable-object boundary, not a URL. Untrusted
callers must never receive a view: it contains financial opening/journal bodies.
An owner-registered route plus trusted precheckout marker control binds all inputs.
"""
import hashlib, json, os, re, subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import contextmanager

REPO='Tdypositive/Cloud-OpsBench'
BRANCH='research/rca-evidence-validation-2026-12-14'
HOME='.github/rca-accounting/v2/validation/'

class Rejected(ValueError): pass
def require(p,m):
    if not p:raise Rejected(m)
def oid(s,n=40):
    return type(s)is str and re.fullmatch('[0-9a-f]{%s}'%n,s) is not None
def obj(kind,b):
    return hashlib.sha1(kind.encode()+b' '+str(len(b)).encode()+b'\0'+b).hexdigest()
def env(d):
    return {'PATH':'/usr/bin:/bin','HOME':str(d),'LANG':'C','GIT_ALLOW_PROTOCOL':'','GIT_TERMINAL_PROMPT':'0','GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':os.devnull,'GIT_NO_REPLACE_OBJECTS':'1','GIT_NO_LAZY_FETCH':'1'}
def git(repo,args,data=None):
    return subprocess.run(['/usr/bin/git','-c','core.hooksPath=/dev/null','-C',str(repo),*args],env=env(repo),input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,timeout=20).stdout
def entries(buf):
    out={}; i=0
    while i<len(buf):
        a=buf.index(b' ',i); z=buf.index(b'\0',a); name=buf[a+1:z]; mode=buf[i:a]
        require(name and name not in out and b'/' not in name and len(buf)>=z+21,'ambiguous tree')
        out[name]=(mode,buf[z+1:z+21].hex());i=z+21
    return out
def check_json_pairs(p):
    d={}
    for k,v in p:require(k not in d,'duplicate key');d[k]=v
    return d
def decode(b):
    return json.loads(b,object_pairs_hook=check_json_pairs,parse_constant=lambda _:(_ for _ in ()).throw(Rejected('nonfinite')))
@contextmanager
def view(*,event,context,plan,approval,source,reviewed_authority,journal_blob,read):
    """Inputs must come from a separately certified grant. Returns ephemeral bare ODB, NOT eligibility.
    Verify only the exact known single-parent corridor, without ancestry bodies off it.
    If unprojectable (e.g. merge in the corridor), stop. Do not fetch the complete repo instead.
    """
    require(context=={'repo':REPO,'branch':BRANCH,'actor':'150166460','attempt':'1'},'wrong owner context')
    b,h=event['before'],event['after']; require(oid(b) and oid(h) and b!=h and oid(source) and oid(plan,64) and oid(approval,64) and oid(reviewed_authority,64) and oid(journal_blob),'unbound ids')
    require(event.get('ref')=='refs/heads/'+BRANCH and event.get('forced') is False and event.get('deleted') is False,'wrong event')
    with TemporaryDirectory(prefix='rq1-finance-view-') as tmp:
        db=Path(tmp);git(db,['init','--bare','--template=','-q']);cache={}
        def get(kind,key,path=None):
            # A private input reader must validate its connection/permissions independently;
            # after it supplies bytes, we verify Git object identity before insertion/use.
            require(oid(key),'bad object id')
            if (kind,key) not in cache:
                z=read(kind,key,path)
                require(type(z) is bytes and len(z)<16_000_000 and obj(kind,z)==key,'input object mismatch')
                require(git(db,['hash-object','-w','-t',kind,'--stdin'],z).decode().strip()==key,'ODB insertion mismatch')
                cache[kind,key]=z
            return cache[kind,key]
        def commit(k):
            raw=get('commit',k);lines=raw.split(b'\n\n',1)[0].splitlines()
            trees=[u[5:].decode('ascii') for u in lines if u.startswith(b'tree ')]
            pars=[u[7:].decode('ascii') for u in lines if u.startswith(b'parent ')]
            require(len(trees)==1 and oid(trees[0]) and all(oid(x) for x in pars),'bad commit');return trees[0],pars
        ht,ps=commit(h);require(ps==[b],'not single-parent push')
        bt,_=commit(b);a,c=bt,ht
        # At every level every sibling must be identical. No sibling tree traversal or old marker body read.
        for name in HOME.rstrip('/').split('/'):
            left=entries(get('tree',a));right=entries(get('tree',c));n=name.encode()
            require(n in left and n in right and left[n][0]==right[n][0]==b'40000','wrong controls tree')
            nxt=left.pop(n)[1],right.pop(n)[1];require(left==right,'mixed change');a,c=nxt
        left=entries(get('tree',a));right=entries(get('tree',c))
        different={k for k in set(left)|set(right) if left.get(k)!=right.get(k)}
        require(different in ({b'preflight-request.json'},{b'live-request.json'}),'not one native marker')
        mk=different.pop();mode='live' if mk.startswith(b'live-') else 'offline'
        require(mk in right and right[mk][0]==b'100644' and (mk not in left or left[mk][0]==b'100644'),'wrong marker')
        required={'schema':2,'owner':BRANCH,'mode':mode,'parent':b,'plan':plan,'approval_sha256':approval}
        body=decode(get('blob',right[mk][1],HOME+mk.decode()))
        require(type(body) is dict and type(body.get('schema'))is int and body==required,'marker not bound')
        cur=b
        for _ in range(96):
            _,ps=commit(cur)
            if cur==source:break
            require(len(ps)==1,'source not on bounded direct chain');cur=ps[0]
        else:raise Rejected('ancestry too long')
        (db/'shallow').write_text(source+'\n',encoding='ascii')
        def item(path):
            ss=path.split('/');rows=left
            for n in ss[:-1]:
                k=n.encode();require(k in rows and rows[k][0]==b'40000','missing allowed directory')
                rows=entries(get('tree',rows[k][1]))
            k=ss[-1].encode();require(k in rows and rows[k][0]==b'100644','missing allowed finance file')
            return get('blob',rows[k][1],HOME+path)
        # Confirm the registered approval is EXACT before any accounting-body read.
        grant=decode(item('approvals/'+plan+'.json'))
        canon=lambda d:(json.dumps(d,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()
        require(hashlib.sha256(canon(grant)).hexdigest()==approval and grant['source_commit']==source and grant['plan']==plan,'wrong registered budget')
        outer=decode(item('plans/'+plan+'.json'))
        require(outer['plan_id']==plan and hashlib.sha256(canon(outer)).hexdigest()==grant['plan_document_sha256'],'wrong registered outer')
        # This method deliberately does not confer admission or read permission. Only the trusted finance
        # process may call it, following independent profile + owner/data scope verification.
        require(outer.get('domain')=='rq1-development-triple-v1' and grant.get('kind')=='native'
                and type(grant.get('arm_token_cap')) is int and grant['arm_token_cap']==4_000_000
                and type(grant.get('batch_cap')) is int and grant['batch_cap']==12_000_000,'not the prospective triple')
        act=decode(item('activation.json'));rec=act['authorized_plans'][plan]
        require(act['branch']==BRANCH and act['mode']=='active' and rec['profile']==outer['domain']
                and rec['authority']=='specific-owner-grant' and rec['reviewed_authority_ref']==reviewed_authority
                and rec['approval_sha256']==approval and rec['source_commit']==source and rec['plan_document_sha256']==grant['plan_document_sha256'],'missing owner binding')
        require(left.get(b'journal.json')==(b'100644',journal_blob),'accounting anchor drift')
        for p in ['opening.json','journal.json']:item(p)
        yield db
