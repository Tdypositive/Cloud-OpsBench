"""One fixed new-run receipt-only audit. Actual invocation requires exact marker and read-only workflow; no generic release, settlement or model path."""
from pathlib import Path
import base64,ctypes,errno,hashlib,io,json,os,re,shutil,socket,ssl,stat,subprocess,sys,tarfile,tempfile,urllib.error,urllib.parse,urllib.request
HERE=Path(__file__).resolve().parent; sys.path.insert(0,str(HERE))
import policy as p
import receipt_gate as g
API='https://api.github.com'; BASE='/repos/'+p.REPO; MAX_META=512<<10; TIMEOUT=25; GPG='/usr/bin/gpg'; MAX_PUBLIC=1024

def hash_file_bytes(data):return hashlib.sha256(data).hexdigest()
def public_unavailable():return g.finalize({},metadata_verified=False,zip_verified=False,gpg_integrity_verified=False)
def validate_public(x):
    fallback=public_unavailable()
    if type(x)is dict and g.canonical(x)==g.canonical(fallback):return fallback
    g.need(type(x)is dict and x.get('status')=='audit-complete')
    expect=g.finalize({'archive':'complete','receipt':x.get('receipt'),'candidate_debit':x.get('candidate_debit')},metadata_verified=True,zip_verified=True,gpg_integrity_verified=True)
    g.need(type(x.get('provider_calls'))is int and type(x.get('writes'))is int and x.get('historical_duplicate_check_done') is False and x.get('settlement_written') is False and x.get('integrity_verified') is True and expect==x and expect['status']=='audit-complete' and g.canonical(expect)==g.canonical(x));return x

def limited_read(path,cap,private=False):
    flags=os.O_RDONLY|os.O_NOFOLLOW;fd=os.open(path,flags)
    with os.fdopen(fd,'rb') as f:
        s=os.fstat(f.fileno());g.need(stat.S_ISREG(s.st_mode) and 0<s.st_size<=cap and (stat.S_IMODE(s.st_mode)==0o600 if private else True));raw=f.read(cap+1);g.need(len(raw)==s.st_size);return raw

def private_write(path,raw):
    g.need(type(raw)is bytes and len(raw)<=g.MAX_GZIP);fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())

def parse(raw):
    x=json.loads(raw,object_pairs_hook=g.unique,parse_constant=g.invalid);g.need(g.canonical(x)==raw);return x

def workdir(*,create=False):
    root=Path(os.environ['RUNNER_TEMP']).resolve(strict=True);g.need(root.is_dir());d=root/'rca-p1-hold-51516093577'
    if create:d.mkdir(mode=0o700,exist_ok=False)
    g.need(not d.is_symlink() and d.is_dir() and d.resolve()==d and stat.S_IMODE(d.stat().st_mode)==0o700);return d

def git(root,*args):
    env={'PATH':os.defpath,'GIT_NO_LAZY_FETCH':'1','GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null','GIT_TERMINAL_PROMPT':'0','LC_ALL':'C'}
    return subprocess.check_output(['git','-C',str(root),'-c','protocol.allow=never',*args],env=env,stderr=subprocess.DEVNULL,timeout=10)

def git_blob(root,commit,path):
    raw=git(root,'ls-tree',commit,'--',path).decode().splitlines();g.need(len(raw)==1);left,right=raw[0].split('\t');mode,typ,sha=left.split();g.need(mode=='100644' and typ=='blob' and right==path and g.hexn(sha,40));return sha

def verify_event():
    e=os.environ;root=Path(e['GITHUB_WORKSPACE']).resolve(strict=True);g.need(HERE==root/p.AUDIT and e['GITHUB_REPOSITORY']==p.REPO and e['GITHUB_REF']=='refs/heads/'+p.BRANCH and e['GITHUB_EVENT_NAME']=='push' and e['GITHUB_RUN_ATTEMPT']=='1' and e['GITHUB_ACTOR_ID']==str(p.ACTOR) and re.fullmatch('[0-9]+',e['GITHUB_RUN_ID']))
    event=json.loads(limited_read(Path(e['GITHUB_EVENT_PATH']),256<<10),object_pairs_hook=g.unique,parse_constant=g.invalid);head=e['GITHUB_SHA'];parent=event.get('before');g.need(g.hexn(head,40) and g.hexn(parent,40) and event.get('after')==head and event.get('ref')==e['GITHUB_REF'] and event.get('forced') is False and event.get('deleted') is False and git(root,'rev-parse','HEAD').decode().strip()==head)
    g.need(git(root,'rev-parse',head+'^@').decode().splitlines()==[parent] and git(root,'rev-parse',parent+'^@').decode().splitlines()==[p.INSTALL_BASE] and git(root,'rev-parse',p.INSTALL_BASE+'^@').decode().splitlines()==[p.TERMINAL] and git(root,'rev-parse',p.INSTALL_BASE+'^{tree}').decode().strip()==p.INSTALL_BASE_ROOT and git(root,'rev-parse',p.TERMINAL+'^{tree}').decode().strip()==p.TERMINAL_ROOT and sorted(git(root,'diff','--no-renames','--name-only',p.TERMINAL,p.INSTALL_BASE).decode().splitlines())==sorted(p.STAGE_PATHS) and git(root,'diff','--no-renames','--name-only',parent,head).decode().splitlines()==[p.REQUEST] and sorted(git(root,'diff','--no-renames','--name-only',p.INSTALL_BASE,parent).decode().splitlines())==sorted(p.INSTALL_PATHS))
    marker=parse(limited_read(root/p.REQUEST,4096));tree=git(root,'rev-parse',parent+'^{tree}').decode().strip();g.need(g.hexn(tree,40));g.need(marker=={'schema':1,'owner':p.BRANCH,'mode':p.MODE,'parent':parent,'installation_tree':tree,'artifact_id':p.ARTIFACT.artifact_id,'run_id':p.ARTIFACT.run_id} and type(marker['schema'])is int and type(marker['artifact_id'])is int and type(marker['run_id'])is int)
    g.need(not git(root,'status','--porcelain','--untracked-files=no'))
    g.need(set(p.SOURCE_SHA)=={'entry.py','receipt_gate.py','child.py'} and all(g.hexn(v,64) and hash_file_bytes(limited_read(HERE/k,128<<10))==v for k,v in p.SOURCE_SHA.items()))
    for name,oid in {'journal.json':p.TERMINAL_JOURNAL,'activation.json':p.TERMINAL_ACTIVATION,'live-request.json':p.LIVE_MARKER,'preflight-request.json':p.FREE_MARKER,'plans/'+p.RECEIPT.plan+'.json':p.PLAN_BLOB,'approvals/'+p.RECEIPT.plan+'.json':p.APPROVAL_BLOB}.items():g.need(git_blob(root,head,p.HOME+'/'+name)==oid and git_blob(root,p.INSTALL_BASE,p.HOME+'/'+name)==oid and git_blob(root,p.TERMINAL,p.HOME+'/'+name)==oid)
    g.need(all(git_blob(root,z,'research/rca_evidence/accounting/typed_source_public.py')==p.REGISTRY_BLOB for z in (head,p.INSTALL_BASE,p.TERMINAL)))
    p.ARTIFACT.validate();p.RECEIPT.validate();return head,int(e['GITHUB_RUN_ID'])

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None

def opener():return urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=ssl.create_default_context()),NoRedirect())
def request(url,token=None):
    headers={'Accept':'application/vnd.github+json','User-Agent':'fixed-p1-receipt-audit','X-GitHub-Api-Version':'2022-11-28'}
    if token is not None:g.need(type(token)is str and 0<len(token)<=4096 and all(32<ord(c)<127 for c in token));headers['Authorization']='Bearer '+token
    return urllib.request.Request(url,headers=headers,method='GET')

def bounded(resp,cap):
    g.need(resp.status==200);h=resp.headers.get('Content-Length')
    if h is not None:g.need(re.fullmatch('[0-9]+',h) is not None and int(h)<=cap)
    data=resp.read(cap+1);g.need(type(data)is bytes and 0<len(data)<=cap and (h is None or len(data)==int(h)));return data

def api_json(http,token,path):
    g.need(path.startswith(BASE+'/') and not path.startswith(BASE+'//') and '\n' not in path and '\r' not in path)
    with http.open(request(API+path,token),timeout=TIMEOUT) as r:return json.loads(bounded(r,MAX_META),object_pairs_hook=g.unique,parse_constant=g.invalid)

def normalized_metadata(http,token):
    r=api_json(http,token,BASE+'/actions/runs/'+str(p.ARTIFACT.run_id));a=api_json(http,token,BASE+'/actions/runs/'+str(p.ARTIFACT.run_id)+'/artifacts?per_page=100');g.need(type(a['total_count'])is int and a['total_count']==1 and len(a['artifacts'])==1);x=a['artifacts'][0];w=x['workflow_run'];g.need(all(type(z)is int and z==p.REPOSITORY_ID for z in (r['repository']['id'],r['head_repository']['id'],w['repository_id'],w['head_repository_id'])))
    run={k:r[k] for k in ('id','head_branch','head_sha','run_attempt','event','status','conclusion','path')};run.update(repository_full_name=r['repository']['full_name'],actor_id=r['actor']['id']);artifact={k:x[k] for k in ('id','name','size_in_bytes','digest','expired')};artifact['workflow_run']={k:w[k] for k in ('id','head_branch','head_sha')};g.need(g.metadata_ok(run,artifact,p.ARTIFACT));return True

def remote_gate(http,token,head,self_run):
    x=api_json(http,token,BASE+'/git/ref/heads/'+urllib.parse.quote(p.BRANCH,safe='/'));g.need(x['ref']=='refs/heads/'+p.BRANCH and x['object']['type']=='commit' and x['object']['sha']==head)
    for state in ('queued','in_progress','waiting','requested','pending'):
        q=urllib.parse.urlencode({'branch':p.BRANCH,'status':state,'per_page':100});x=api_json(http,token,BASE+'/actions/runs?'+q);g.need(type(x['total_count'])is int and 0<=x['total_count']<=1 and len(x['workflow_runs'])==x['total_count'] and all(type(r['id'])is int and r['id']==self_run and r['head_sha']==head and r['run_attempt']==1 and r['path']==p.WORKFLOW for r in x['workflow_runs']))
    return normalized_metadata(http,token)

def redirect_url(url):
    g.need(type(url)is str and 0<len(url)<=8192 and all(32<ord(c)<127 for c in url));x=urllib.parse.urlsplit(url);h=x.hostname;g.need(x.scheme=='https' and h and not x.username and not x.password and x.port in (None,443) and not x.fragment and x.path.startswith('/'))
    # Authenticated GitHub API's one short-lived HTTPS storage redirect; never send authorization to storage.
    allowed=('blob.core.windows.net','actions.githubusercontent.com','githubusercontent.com');g.need(any(h==a or h.endswith('.'+a) for a in allowed));return url

def download_zip(http,token,b):
    b.validate();uri=API+BASE+'/actions/artifacts/'+str(b.artifact_id)+'/zip'
    try:
        with http.open(request(uri,token),timeout=TIMEOUT) as response:return bounded(response,b.archive_bytes)
    except urllib.error.HTTPError as exc:
        try:g.need(exc.code in (301,302,303,307,308));u=redirect_url(exc.headers.get('Location'))
        finally:exc.close()
    # Do not use the Authorization header, API URL or referral on this second request.
    with http.open(urllib.request.Request(u,headers={'User-Agent':'fixed-p1-receipt-audit'},method='GET'),timeout=TIMEOUT) as response:return bounded(response,b.archive_bytes)

def get_cipher(d):
    # Reverify the complete immutable artifact ZIP digest in the decrypt/publish step.
    # No trust in a mutable ciphertext/proof pair between steps.
    z=limited_read(d/'verified-encrypted-artifact.zip',g.MAX_ZIP,private=True)
    return g.verified_ciphertext(z,p.ARTIFACT)

def fetch(head,self_run):
    # No decrypt or provider credential in fetch stage.
    g.need(not any(k in os.environ for k in ('V2_RECEIPT_ARCHIVE_PASSWORD','RCA_QWEN38_PILOT_KEY','V2_MODEL_KEY','OPENAI_API_KEY')));token=os.environ.pop('GH_READ_TOKEN');http=opener();g.need(remote_gate(http,token,head,self_run));z=download_zip(http,token,p.ARTIFACT);g.verified_ciphertext(z,p.ARTIFACT);g.need(remote_gate(http,token,head,self_run));d=workdir(create=True);private_write(d/'verified-encrypted-artifact.zip',z)

# GPG is allowed only local AF_UNIX agent sockets; no inet/raw socket can be created or inherited. Child denies all sockets.
class Cmp(ctypes.Structure):_fields_=[('arg',ctypes.c_uint),('op',ctypes.c_uint),('datum_a',ctypes.c_uint64),('datum_b',ctypes.c_uint64)]
def gpg_no_inet():
    lib=ctypes.CDLL('libseccomp.so.2',use_errno=True);P=ctypes.c_void_p;U=ctypes.c_uint;I=ctypes.c_int
    lib.seccomp_init.argtypes=[U];lib.seccomp_init.restype=P;lib.seccomp_rule_add_array.argtypes=[P,U,I,U,ctypes.POINTER(Cmp)];lib.seccomp_rule_add_array.restype=I;lib.seccomp_syscall_resolve_name.argtypes=[ctypes.c_char_p];lib.seccomp_syscall_resolve_name.restype=I;lib.seccomp_load.argtypes=[P];lib.seccomp_load.restype=I;lib.seccomp_release.argtypes=[P]
    ctl=lib.seccomp_init(0x7fff0000);g.need(bool(ctl));deny=0x00050000|errno.EPERM;condition=Cmp(0,1,int(socket.AF_UNIX),0)
    for name in ('socket','socketpair'):
        nr=lib.seccomp_syscall_resolve_name(name.encode());g.need(nr>=0 and lib.seccomp_rule_add_array(ctl,deny,nr,1,ctypes.byref(condition))==0)
    for name in ('socketcall','io_uring_setup','io_uring_enter','io_uring_register'):
        nr=lib.seccomp_syscall_resolve_name(name.encode())
        if nr>=0:g.need(lib.seccomp_rule_add_array(ctl,deny,nr,0,None)==0)
    g.need(lib.seccomp_load(ctl)==0);lib.seccomp_release(ctl)
    # Directly test forbidden internet socket creation in the filtered GPG subprocess.
    try:
        s=socket.socket(socket.AF_INET,socket.SOCK_STREAM);s.close();raise ValueError('network denial absent')
    except PermissionError:pass

def gpg_integrity(raw,rc):
    try:
        g.need(type(rc)is int and rc==0 and type(raw)is bytes and 0<len(raw)<=8192);lines=raw.splitlines();g.need(all(x.startswith(b'[GNUPG:] ') for x in lines));tokens=[];info=[]
        allowed={b'NEED_PASSPHRASE_SYM',b'INQUIRE_MAXLEN',b'PINENTRY_LAUNCHED',b'BEGIN_DECRYPTION',b'DECRYPTION_INFO',b'PLAINTEXT',b'PLAINTEXT_LENGTH',b'DECRYPTION_OKAY',b'GOODMDC',b'END_DECRYPTION',b'SUCCESS'}
        for line in lines:
            fields=line[9:].split();g.need(bool(fields) and fields[0] in allowed);tokens.append(fields[0]);
            if fields[0]==b'DECRYPTION_INFO':info.append(fields[1:])
        for name in (b'BEGIN_DECRYPTION',b'END_DECRYPTION',b'DECRYPTION_OKAY',b'GOODMDC',b'DECRYPTION_INFO',b'PLAINTEXT',b'NEED_PASSPHRASE_SYM'):g.need(tokens.count(name)==1)
        g.need(info in ([[b'2',b'9',b'0']],[[b'2',b'9']])) # AES256 + MDC; fail closed on other version/AEAD.
        first=tokens.index(b'BEGIN_DECRYPTION');last=tokens.index(b'END_DECRYPTION');g.need(first<last and all(first<tokens.index(x)<last for x in (b'DECRYPTION_INFO',b'PLAINTEXT',b'DECRYPTION_OKAY',b'GOODMDC')));return True
    except Exception:return False

def clean_env(homedir):return {'PATH':'/usr/bin:/bin','HOME':str(homedir),'GNUPGHOME':str(homedir),'LC_ALL':'C'}
def gpg_common(home):return [GPG,'--no-options','--homedir',str(home),'--batch','--no-tty','--quiet','--pinentry-mode','loopback','--no-symkey-cache','--no-auto-key-retrieve','--no-auto-key-import']
def passbytes(secret):
    g.need(type(secret)is str and 0<len(secret.encode())<=1024 and not any(c in secret for c in '\n\r\0'));return secret.encode()+b'\n'

def run_pipeline(cipher,secret,work,mode,*,popen=subprocess.Popen):
    """No GitHub SDK/token, no model. GPG input is exact verified encrypted bytes in an anonymous FD.
    Child reads only inherited gzip pipe. Never publish provisional data.
    """
    g.need(mode in ('actual','self-test') and type(cipher)is bytes and 0<len(cipher)<=g.MAX_GZIP);out=public_unavailable();gp=cp=None;rd=wr=None;pwd=passbytes(secret)
    try:
        with tempfile.TemporaryDirectory(prefix='gpg-home-',dir=work) as homedir, tempfile.TemporaryFile(dir=work) as encrypted, tempfile.TemporaryFile(dir=work) as status, tempfile.TemporaryFile(dir=work) as childout:
            home=Path(homedir);os.chmod(home,0o700);encrypted.write(cipher);encrypted.flush();encrypted.seek(0)
            rd,wr=os.pipe();os.write(wr,pwd);os.close(wr);wr=None;del pwd
            gp=popen(gpg_common(home)+['--passphrase-fd',str(rd),'--status-fd',str(status.fileno()),'--decrypt'],stdin=encrypted,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,pass_fds=(rd,status.fileno()),close_fds=True,env=clean_env(home),cwd='/',preexec_fn=gpg_no_inet);os.close(rd);rd=None
            cp=popen([sys.executable,'-I','-S','-B',str(HERE/'child.py'),mode,str(gp.stdout.fileno())],stdin=subprocess.DEVNULL,stdout=childout,stderr=subprocess.DEVNULL,pass_fds=(gp.stdout.fileno(),),close_fds=True,env={'LC_ALL':'C'},cwd='/');gp.stdout.close()
            child_rc=cp.wait(timeout=18);gpg_rc=gp.wait(timeout=12);status.seek(0);s=status.read(8193);childout.seek(0);raw=childout.read(MAX_PUBLIC+1)
            g.need(child_rc==0 and len(raw)<=MAX_PUBLIC);provisional=parse(raw);out=g.finalize(provisional,metadata_verified=True,zip_verified=True,gpg_integrity_verified=gpg_integrity(s,gpg_rc));validate_public(out)
    except BaseException:out=public_unavailable()
    finally:
        for fd in (rd,wr):
            if fd is not None:os.close(fd)
        for job in (cp,gp):
            if job is None:continue
            if job.poll() is None:
                job.kill()
                try:job.wait(timeout=5)
                except Exception:pass
            for fd in (job.stdin,job.stdout):
                if fd is not None:
                    try:fd.close()
                    except Exception:pass
    return out

def deny_python_network():
    def denied(event,args):
        if event.startswith('socket.'):raise PermissionError('isolated receipt stage')
    sys.addaudithook(denied)

def decrypt(head):
    g.need(not any(k in os.environ for k in ('GH_READ_TOKEN','GITHUB_TOKEN','RCA_QWEN38_PILOT_KEY','V2_MODEL_KEY','OPENAI_API_KEY','RCA_API_KEY')));secret=os.environ.pop('V2_RECEIPT_ARCHIVE_PASSWORD');d=workdir();cipher=get_cipher(d)
    deny_python_network()
    out=run_pipeline(cipher,secret,d,'actual');del secret,cipher;validate_public(out);private_write(d/'result.json',g.canonical(out))

def publish(head,self_run):
    token=os.environ.pop('GH_READ_TOKEN');g.need(remote_gate(opener(),token,head,self_run));d=workdir();get_cipher(d);out=validate_public(parse(limited_read(d/'result.json',MAX_PUBLIC,private=True)));return out

def synthetic_selftest():
    g.need(not any(k in os.environ for k in ('V2_RECEIPT_ARCHIVE_PASSWORD','GH_READ_TOKEN','GITHUB_TOKEN','RCA_QWEN38_PILOT_KEY','OPENAI_API_KEY')));runner=Path(os.environ['RUNNER_TEMP']).resolve(strict=True)
    # The only local encryption in actual workflow: fixed fake record and fake passphrase, no actual artifact.
    sink=io.BytesIO();blob=g.canonical(p.FIXTURE_RECEIPT)
    with tarfile.open(fileobj=sink,mode='w:gz',format=tarfile.GNU_FORMAT) as t:
        i=tarfile.TarInfo(p.FIXTURE.target);i.size=len(blob);t.addfile(i,io.BytesIO(blob))
    with tempfile.TemporaryDirectory(prefix='selftest-',dir=runner) as tmp:
        d=Path(tmp);home=d/'gnupg';home.mkdir(mode=0o700);encrypted=d/'synthetic.gpg';secret='synthetic-receipt-self-test-not-a-secret';rd,wr=os.pipe()
        try:
            os.write(wr,passbytes(secret));os.close(wr);wr=None
            r=subprocess.run(gpg_common(home)+['--passphrase-fd',str(rd),'--symmetric','--cipher-algo','AES256','--output',str(encrypted)],input=sink.getvalue(),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,pass_fds=(rd,),env=clean_env(home),cwd='/',close_fds=True,timeout=18,preexec_fn=gpg_no_inet);g.need(r.returncode==0)
        finally:
            os.close(rd)
            if wr is not None:os.close(wr)
        out=run_pipeline(limited_read(encrypted,g.MAX_GZIP),secret,d,'self-test');g.need(out['status']=='audit-complete' and out['receipt']=='valid' and out['candidate_debit']==p.FIXTURE_DEBIT)
    # Not a diagnosis or an actual artifact receipt.
    print('{"synthetic_receipt_selftest":"passed"}',flush=True)

def main():
    mode=sys.argv[1] if len(sys.argv)==2 else '';g.need(mode in ('verify','self-test','fetch','decrypt','publish','cleanup'))
    if mode=='publish':
        try:head,self_run=verify_event();out=publish(head,self_run)
        except BaseException:out=public_unavailable()
        print(json.dumps({'new_hold_receipt_audit':out},sort_keys=True,separators=(',',':')),flush=True);return
    if mode=='cleanup':
        try:
            verify_event();d=workdir();shutil.rmtree(d)
        except BaseException:pass
        return
    head,self_run=verify_event()
    if mode=='self-test':synthetic_selftest()
    elif mode=='fetch':fetch(head,self_run)
    elif mode=='decrypt':decrypt(head)
if __name__=='__main__':
    try:main()
    except BaseException:sys.exit(1)
