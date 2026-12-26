"""Fixed-origin GET-only Git metadata/content interface. Every body use requires a checked path/OID/length
from a scoped caller. No checkout, archive, list-all or fallback; latest ref and Actions receipts are private gates."""
import base64,hashlib,http.client,json,ssl,re
from rq1_profile import *
def strict(b):
    def pairs(p):
        d={}
        for k,v in p:require(k not in d);d[k]=v
        return d
    return json.loads(b,object_pairs_hook=pairs,parse_constant=lambda _:require(False))
def gid(t,z):return hashlib.sha1(t.encode()+b' '+str(len(z)).encode()+b'\0'+z).hexdigest()
class API:
    def __init__(self,token):self.token=token;self.visits=0;self.bytecount=0;self.cache={};require(type(token)is str and bool(token))
    def _get(self,path,bound):
        require(type(path)is str and path.startswith('/') and '\n' not in path and 0<bound<=6_500_000 and self.visits<1600 and self.bytecount<88_000_000);self.visits+=1
        c=http.client.HTTPSConnection('api.github.com',443,timeout=18,context=ssl.create_default_context())
        try:
            c.request('GET','/repos/'+REPO+path,headers={'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28','Accept-Encoding':'identity','User-Agent':'registered-rq1-v1'})
            r=c.getresponse();require(r.status==200 and not r.getheader('Location') and r.getheader('Content-Encoding','identity')=='identity');z=r.read(bound+1);self.bytecount+=len(z);require(len(z)<=bound and self.bytecount<=88_000_000);return strict(z)
        finally:c.close()
    def current(self):
        a=self._get('/git/ref/heads/'+OWNER,16_384);require(a['ref']=='refs/heads/'+OWNER and a['object']['type']=='commit' and hexid(a['object']['sha'],40));return a['object']['sha']
    def meta(self,f,h):
        require(f in ('trees','commits') and hexid(h,40))
        if (f,h) not in self.cache:self.cache[f,h]=self._get('/git/'+f+'/'+h,1_000_000)
        a=self.cache[f,h];require(a['sha']==h);return a
    def tree(self,h):return self.meta('trees',h)
    def blob(self,h,n):
        require(hexid(h,40) and type(n)is int and 0<=n<=4_000_000);a=self._get('/git/blobs/'+h,min(6_500_000,2*n+4000))
        require(a['sha']==h and a['encoding']=='base64' and type(a['size'])is int and a['size']==n);z=base64.b64decode(''.join(a['content'].split()),validate=True);require(len(z)==n and gid('blob',z)==h);return z
    def doc(self,root,path):
        m,h,n=self.entry(root,path);require(m=='100644' and type(n)is int and n<=1_000_000);return strict(self.blob(h,n))
    def entry(self,root,path,*,optional=False):
        from route_metadata import _tree
        parts=path.split('/');require(parts and all(x not in ('','.','..') for x in parts));h=root
        for i,k in enumerate(parts):
            a=_tree(self.tree(h),h);row=a.get(k)
            if row is None and optional:return None
            require(row is not None)
            if i==len(parts)-1:return row
            require(row[0]=='040000');h=row[1]
    def original_free(self,head,pid,approved):
        # An authentic, successful offline run from the immediately preceding head. The marker alone is not a receipt.
        c=self.meta('commits',head);require(len(c['parents'])==1);base=c['parents'][0]['sha']
        req=self.doc(c['tree']['sha'],HOME+'preflight-request.json')
        require(same(req,{'schema':2,'owner':OWNER,'mode':'offline','parent':base,'plan':pid,'approval_sha256':approved}))
        rr=self._get('/actions/runs?head_sha='+head+'&per_page=2',500_000)
        require(rr['total_count']==1 and len(rr['workflow_runs'])==1);r=rr['workflow_runs'][0]
        require(type(r['id'])is int and r['id']>0 and r['head_sha']==head and r['head_branch']==OWNER and r['event']=='push' and r['run_attempt']==1 and r['status']=='completed' and r['conclusion']=='success' and r['path']=='.github/workflows/rca-branch-accounting-v2.yml' and r['repository']['full_name']==REPO and str(r['actor']['id'])=='150166460')
        x=self._get('/actions/runs/'+str(r['id'])+'/attempts/1/jobs?per_page=5',900_000);require(x['total_count']==2)
        jobs={j['name']:j for j in x['jobs']};require(set(jobs)=={'verify','authorized_batch'} and jobs['verify']['conclusion']=='success' and jobs['authorized_batch']['conclusion']=='skipped')
        require(any(s['name']=='Run the original gate on the exact RQ1 finance view' and s['conclusion']=='success' for s in jobs['verify']['steps']))
        return r['id']
    def technical_pass(self,source):
        # Future registration may freeze ONLY the actual successful one-shot technical head. No retest/live fallback.
        c=self.meta('commits',source);require(len(c['parents'])==1);install=c['parents'][0]['sha']
        from smart_https import CONTROL
        require([p['sha'] for p in self.meta('commits',install)['parents']]==[CONTROL])
        m=self.doc(c['tree']['sha'],HOME+'preflight-request.json')
        require(same(m,{'schema':4,'owner':OWNER,'mode':'one-public-commit-transport-only','parent':install,'subject':CONTROL}))
        x=self._get('/actions/runs?head_sha='+source+'&per_page=2',500000);require(x['total_count']==1 and len(x['workflow_runs'])==1)
        r=x['workflow_runs'][0];require(type(r['id'])is int and r['id']>0 and r['head_sha']==source and r['head_branch']==OWNER and r['event']=='push' and r['run_attempt']==1 and r['status']=='completed' and r['conclusion']=='success' and r['path']=='.github/workflows/rca-branch-accounting-v2.yml' and r['repository']['full_name']==REPO and str(r['actor']['id'])=='150166460')
        j=self._get('/actions/runs/'+str(r['id'])+'/attempts/1/jobs?per_page=5',900000);require(j['total_count']==2);js={a['name']:a for a in j['jobs']};require(set(js)=={'verify','authorized_batch'} and js['authorized_batch']['conclusion']=='skipped' and js['verify']['conclusion']=='success')
        passed={step['name'] for step in js['verify']['steps'] if step['conclusion']=='success'}
        require({'Confirm read-only access to this running financial workflow','Check one public commit header with no token and no checkout','Check RQ1 host isolation and synthetic output custody'}<=passed)
        return r['id']
