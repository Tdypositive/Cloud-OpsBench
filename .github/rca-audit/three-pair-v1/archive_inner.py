"""Offline one-shot bound reader. No provider, archive egress, score/benchmark, external account or study entrypoint."""
import contextlib,gzip,hashlib,io,json,os,pathlib,resource,stat,subprocess,sys,tarfile,tempfile,zipfile,zlib
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from guard import need,scope_files,permitted_members,artifact_bytes,Reject
CODE=pathlib.Path(__file__).resolve().parent
M=1024*1024
def unique(pairs):
    d={}
    for k,v in pairs:
        need(k not in d);d[k]=v
    return d
def parse(b):return json.loads(b,object_pairs_hook=unique,parse_constant=lambda _:(_ for _ in ()).throw(Reject()))
def wire(v):return json.dumps(v,sort_keys=True,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode()
def load_policy():return parse((CODE/"policy.json").read_bytes())
def member(zipdata,row):
    artifact_bytes(row,zipdata)
    with zipfile.ZipFile(io.BytesIO(zipdata)) as z:
        names=z.infolist();need(len(names)==1 and not z.comment)
        obj=names[0];ft=stat.S_IFMT(obj.external_attr>>16)
        need(obj.orig_filename==obj.filename=="v2-sealed.gpg" and not(obj.flag_bits&1) and ft in (0,stat.S_IFREG) and not obj.is_dir() and obj.compress_type in (0,8) and 0<obj.file_size<=4*M)
        with z.open(obj) as stream:
            data=stream.read(4*M+1);need(len(data)==obj.file_size and not stream.read(1))
        return data
def selected(row,tarraw):
    need(type(tarraw)is bytes and 1024<=len(tarraw)<=256*M)
    with tarfile.open(fileobj=io.BytesIO(tarraw),mode="r:") as t:
        head=[];members={}
        for m in t:
            need(len(head)<4096 and not m.pax_headers and m.sparse is None)
            need(m.type in (tarfile.DIRTYPE,tarfile.REGTYPE,tarfile.AREGTYPE) and not m.linkname)
            head.append((m.name,"directory" if m.isdir() else "file",m.size));members[m.name]=m
        need(1024<=len(tarraw)-t.offset<=10240 and not any(tarraw[t.offset:]))
        paths=scope_files(row,head);allow,marks,_=permitted_members(row)
        out={}
        for path in paths:
            m=members[path];stream=t.extractfile(m);need(stream is not None)
            with stream:
                raw=stream.read(min(m.size+1,24*M+1));need(len(raw)==m.size and not stream.read(1))
            out[allow[path]]=raw
        need(len(out)==11)
        return out
def inflate(src):
    # Strictly one gzip member. Limit total output while decompressing, not retrospectively.
    z=zlib.decompressobj(31)
    y=z.decompress(src,256*M+1)
    need(len(y)<=256*M and not z.unconsumed_tail and not z.unused_data and z.eof)
    return y
def gpg(data,pwd,home,operation):
    # Private RAM-only workdir in the production container. No secret in argv or child env.
    need(operation in ("decrypt","fixture-encrypt") and type(data)is bytes and 0<len(data)<=4*M)
    prefix=["/usr/bin/gpg","--homedir",str(home),"--batch","--quiet","--yes","--no-options","--no-symkey-cache","--no-auto-key-retrieve","--pinentry-mode","loopback","--passphrase-fd","0"]
    args=["--decrypt"] if operation=="decrypt" else ["--symmetric","--cipher-algo","AES256"]
    with tempfile.TemporaryFile(dir=home) as f, tempfile.TemporaryFile(dir=home) as o:
        f.write(data);f.flush();f.seek(0)
        r=subprocess.run(prefix+args+["--output","-","/proc/self/fd/"+str(f.fileno())],input=pwd+b"\n",pass_fds=(f.fileno(),),stdout=o,stderr=subprocess.DEVNULL,env={"PATH":"/usr/bin:/bin","HOME":str(home),"GNUPGHOME":str(home),"LC_ALL":"C"},timeout=45)
        need(r.returncode==0);n=o.tell();need(0<n<=4*M);o.seek(0);return o.read(n)
def read_one(row,zipdata,pwd,home):
    return selected(row,inflate(gpg(member(zipdata,row),pwd,home,"decrypt")))
def check_report(report, rows):
    from archive_payload import validate_payload
    need(type(report)is dict and set(report)=={"pairs","schema"} and report["schema"]=="three_pairs_v1" and type(report["pairs"])is list and len(report["pairs"])==len(rows)==3)
    for i,(z,r) in enumerate(zip(report["pairs"],rows),1):
        need(type(z)is dict and set(z)=={"ordinal","state","data"} and type(z["ordinal"])is int and z["ordinal"]==i)
        if z["state"]=="unavailable":need(z["data"] is None)
        else:
            need(z["state"] in ("complete","partial") and validate_payload(z["data"],r) is True)
            n=sum(v is not None for v in z["data"]["process"]["arms"].values());need(n==(2 if z["state"]=="complete" else 1))
    need(len(wire(report))<100000)
    return report
def child_projection(row, blobs):
    # New interpreter after exec: no password, home, GitHub token, tar or pending observations.
    faces=[]; payload=[]
    try:
        for (arm,name),body in sorted(blobs.items()):
            fd=os.memfd_create("selected",os.MFD_CLOEXEC);faces.append(fd)
            f=os.fdopen(fd,"wb",closefd=False);f.write(body);f.close();os.lseek(fd,0,os.SEEK_SET)
            payload.append([arm,name,fd,len(body)])
        r=subprocess.run([sys.executable,"-I","-S","-B",str(CODE/"archive_inner.py"),"project",str(row["ordinal"])],
            input=wire(payload),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,pass_fds=tuple(faces),
            env={},cwd="/",timeout=45)
        need(r.returncode==0 and len(r.stdout)<=16000);return parse(r.stdout)
    finally:
        for fd in faces:os.close(fd)
def project_selected(row):
    from archive_payload import read_payload,validate_payload,preload
    import branch_process_child as frozen
    preload()
    # Resolve all code/data recipes BEFORE receiving the selected trace bytes.
    allow0,_,_=permitted_members(row); want=set(allow0.values())
    spec=parse(sys.stdin.buffer.read(4096));need(type(spec)is list and len(spec)==len(want)==11)
    seen=set();buf={};size=0
    for a,n,fd,k in spec:
        need((a,n) in want and (a,n) not in seen and type(fd)is int and fd>2 and type(k)is int and 0<k<=24*M and os.fstat(fd).st_size==k)
        seen.add((a,n));size+=k
    need(size<=96*M)
    frozen.limit()
    for a,n,fd,k in spec:buf[a,n]=frozen.readfd(fd,k)
    result=read_payload(row,buf);need(validate_payload(result,row) is True)
    wire_result=wire(result);need(len(wire_result)<=16000);os.write(1,wire_result)
def extract(rows,root,pwd,home):
    # Nobody simulates a completed arm when a document is absent or oversized.
    from archive_payload import validate_payload
    reports=[]
    for r in rows:
        state="unavailable";data=None
        try:
            p=root/(str(r["ordinal"])+".zip");need(p.stat().st_size==r["size"]<=M)
            blobs=read_one(r,p.read_bytes(),pwd,home)
            v=child_projection(r,blobs);need(validate_payload(v,r) is True)
            n=sum(x is not None for x in v["process"]["arms"].values())
            if n: data=v;state="complete" if n==2 else "partial"
        except Exception:pass
        reports.append({"ordinal":r["ordinal"],"state":state,"data":data})
    return check_report({"schema":"three_pairs_v1","pairs":reports},rows)
def confined():
    # Inside the checked Docker config, not a replacement for host-side inspect.
    need(os.getuid()==os.geteuid()==65534 and not os.environ.get("GITHUB_TOKEN") and not os.environ.get("GH_READ"))
    st=pathlib.Path("/proc/self/status").read_text().splitlines()
    need("NoNewPrivs:\t1" in st and "CapEff:\t0000000000000000" in st)
    need({x.name for x in pathlib.Path("/sys/class/net").iterdir()}=={"lo"})
    need(not os.path.exists("/var/run/docker.sock") and not any(os.environ.get(n) for n in ("GITHUB_OUTPUT","ACTIONS_RUNTIME_TOKEN","GITHUB_STEP_SUMMARY","AUDIT_PASS","QWEN_API_KEY")))
    # File-size/CPU/stack caps inherited by gpg, which never receives a raw outbound handle.
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));resource.setrlimit(resource.RLIMIT_FSIZE,(8*M,8*M));resource.setrlimit(resource.RLIMIT_NOFILE,(128,128))
def main():
    confined(); op=sys.argv[1];rows=load_policy()["study"]
    if op=="project":
        n=int(sys.argv[2]);need(1<=n<=3);project_selected(rows[n-1]);return
    if op=="probe":
        from archive_fixture import run
        run();sys.stdout.buffer.write(b"probe-ok");return
    if op=="publish":
        raw=sys.stdin.buffer.read(100001);need(len(raw)<=100000)
        safe=wire(check_report(parse(raw),rows));sys.stdout.buffer.write(safe);return
    need(op=="read")
    pwd=sys.stdin.buffer.read(4097);need(1<=len(pwd)<=4096 and b"\n" not in pwd and b"\0" not in pwd)
    with tempfile.TemporaryDirectory(dir="/tmp") as h:result=extract(rows,pathlib.Path("/cipher"),pwd,pathlib.Path(h))
    safe=wire(result);sys.stdout.buffer.write(safe)
if __name__=="__main__":
    try: main()
    except BaseException: os._exit(3)
