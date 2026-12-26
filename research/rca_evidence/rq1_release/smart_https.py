"""Standard smart HTTPS for the fixed trusted repository. No clone, auth material, redirect, retry, URL parameters from callers or pack buffering."""
import contextlib,http.client,ssl,time
from git_meta_wire import request_commit,wire_request,oid,Reject,must
HOST='github.com'
REPO_PATH='/Tdypositive/Cloud-OpsBench.git'
CONTROL='56dbd964845ede7e7be73f7c3d82ce833dc27dfe'
CONTROL_ROOT='fe81b01bae2efb2f50a21a5df687f02bb9cf24e0'
CONTROL_PARENT='092818226732406f5e384183906c4ce5511cb11a'
class Limited:
    def __init__(self,f,n):self.f=f;self.remaining=n;self.end=time.monotonic()+45
    def read(self,n):
        must(type(n)is int and 0<n<=self.remaining and time.monotonic()<self.end)
        b=self.f.read(n);must(type(b)is bytes and len(b)<=n);self.remaining-=len(b);return b
class Prefix:
    def __init__(self,p,f):self.prefix=p;self.f=f
    def read(self,n):
        if not self.prefix:return self.f.read(n)
        a=self.prefix[:n];self.prefix=self.prefix[n:];return a+(self.f.read(n-len(a)) if len(a)<n else b'')
@contextlib.contextmanager
def _https(fetch=False,payload=None):
    method='POST' if fetch else 'GET';path=REPO_PATH+('/git-upload-pack' if fetch else '/info/refs?service=git-upload-pack')
    ty='application/x-git-upload-pack-'+('result' if fetch else 'advertisement')
    c=http.client.HTTPSConnection(HOST,443,timeout=12,context=ssl.create_default_context())
    headers={'Git-Protocol':'version=2','User-Agent':'rq1-commit-view/1','Accept':ty,'Accept-Encoding':'identity','Connection':'close'}
    if fetch:headers['Content-Type']='application/x-git-upload-pack-request'
    try:
        c.request(method,path,body=payload,headers=headers);resp=c.getresponse()
        must(resp.status==200 and resp.getheader('Location') is None and resp.getheader('Content-Encoding','identity')=='identity' and resp.getheader('Content-Type','').lower()==ty)
        budget=160000 if fetch else 32768;cl=resp.getheader('Content-Length')
        must(cl is None or cl.isascii() and cl.isdigit() and 0<int(cl)<=budget)
        f=Limited(resp,budget+1)
        if not fetch:
            first=f.read(4)
            if first==b'001e':
                must(f.read(26)==b'# service=git-upload-pack\n' and f.read(4)==b'0000')
            else:f=Prefix(first,f)
        yield f
    finally:c.close()
def _read_registered(want,approved):
    # Do not call except from an authenticated control-plane admission with exact captured ancestors.
    def fetch(req):
        must(req==wire_request(want));return _https(True,req)
    return request_commit(want,approved,lambda:_https(),fetch)
def public_probe():
    # Commit message never leaves this function. Other repos, OIDs, credentials and official data are not parameters.
    raw=_read_registered(CONTROL,frozenset([CONTROL]));head=raw.split(b'\n\n',1)[0].splitlines()
    must([x[5:].decode() for x in head if x.startswith(b'tree ')]==[CONTROL_ROOT] and
         [x[7:].decode() for x in head if x.startswith(b'parent ')]==[CONTROL_PARENT])
    return 'PUBLIC_CONTROL_COMMIT_VERIFIED'
