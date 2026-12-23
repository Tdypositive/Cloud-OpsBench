"""Fixed actions entry point. Opens only allowed GitHub metadata, encrypted archives, and public dependencies. No legacy/live/model code."""
import base64,contextlib,hashlib,http.client,io,json,os,pathlib,re,resource,shutil,subprocess,sys,tempfile,urllib.error,urllib.parse,urllib.request,zipfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
OLD=pathlib.Path(__file__).resolve().parent.parent/"three-pair-v1"
def pin(path,oid):
    raw=path.read_bytes();n=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest();
    if n!=oid:raise ValueError("unavailable")
pin(OLD/"guard.py","661063b73f705966375522c601713c0c5824b535");sys.path.insert(1,str(OLD))
from guard import need,qualify,artifact_bytes,link_plan,link_trigger
HERE=pathlib.Path(__file__).resolve().parent
P=json.loads((HERE/"policy.json").read_bytes())
ROOT=".github/rca-audit/two-pair-link-audit-v2/"
WF=".github/workflows/rca-two-pair-link-audit.yml"
SOURCE=["archive_inner.py","archive_fixture.py","policy.json","archive_payload.py"]
STAGED=sorted([WF]+[ROOT+x for x in SOURCE+["host.py"]])
R=pathlib.Path(os.environ.get("RUNNER_TEMP","/invalid"))/"fixed-two-pair-link-audit"
IM=P["image"]
def cmd(argv,limit=100000,**kw):
    kw.setdefault("env",{"PATH":os.defpath});r=subprocess.run(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=90,**kw);need(r.returncode==0 and len(r.stdout)<=limit);return r.stdout
def digest(b):return hashlib.sha256(b).hexdigest()
def gitoid(b):return hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()
def git(*args):return cmd(["git","-c","protocol.allow=never",*args],env={"PATH":os.defpath,"GIT_NO_LAZY_FETCH":"1","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null","GIT_TERMINAL_PROMPT":"0"}).decode()
def changed(a,b):return [line.split("\t") for line in git("diff","--name-status","--no-renames",a,b,"--").splitlines()]
def event_gate():
    e=json.loads(pathlib.Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
    a=e["after"];b=e["before"];base=P["install_base"]
    need(os.environ.get("RUNNER_DEBUG")!="1" and os.environ["GITHUB_TRIGGERING_ACTOR"]==os.environ["GITHUB_ACTOR"] and os.environ["GITHUB_SHA"]==a and e["sender"]["id"]==P["actor_id"])
    ctx=dict(event_name=os.environ["GITHUB_EVENT_NAME"],ref=os.environ["GITHUB_REF"],run_attempt=int(os.environ["GITHUB_RUN_ATTEMPT"]),
      actor_id=int(os.environ["GITHUB_ACTOR_ID"]),triggering_actor_id=int(os.environ["GITHUB_ACTOR_ID"]),repository_id=int(os.environ["GITHUB_REPOSITORY_ID"]),forced=e["forced"],created=e["created"],deleted=e["deleted"],before=b,after=a)
    need(all(type(x)is str and re.fullmatch("[0-9a-f]{40}",x) for x in (a,b,base)) and git("rev-parse","HEAD").strip()==a)
    par=lambda s:git("show","-s","--format=%P",s).strip().split()
    title=e["head_commit"]["message"];need(git("show","-s","--format=%s",a).strip()==title)
    read=(title==P["read_title"]);need(read or title==P["probe_title"])
    probe=b if read else a; install=(par(probe) if read else [b]);need(len(install)==1);install=install[0]
    need(par(probe)==[install] and par(install)==[base] and (not read or par(a)==[probe]))
    need(changed(install,probe)==[["A",P["probe_path"]]] and not git("ls-tree",install,"--",P["trigger_path"],P["probe_path"]).strip() and
        git("show",probe+":"+P["probe_path"]).encode()==(b'{"audit":"synthetic-two-pair-linkage-v2","version":2}'+bytes([10])) and
        git("show","-s","--format=%s",probe).strip()==P["probe_title"])
    need(sorted(changed(base,install))==sorted([["A",p] for p in STAGED]))
    need(all(ctx[k]==v for k,v in dict(event_name="push",ref="refs/heads/"+P["branch"],run_attempt=1,actor_id=P["actor_id"],triggering_actor_id=P["actor_id"],repository_id=P["repository_id"],forced=False,created=False,deleted=False,before=b,after=a).items()))
    if read:
        old={"sha":b,"parents":[install],"diff":changed(install,b),"marker_present":bool(git("ls-tree",b,"--",P["trigger_path"]).strip())}
        new={"sha":a,"parents":par(a),"marker_bytes":git("show",a+":"+P["trigger_path"]).encode()}
        need(not old["marker_present"] and new["marker_bytes"]==(b'{"audit":"owner-two-pair-linkage-v2","version":2}'+bytes([10])) and changed(b,a)==[["A",P["trigger_path"]]])
    else:
        need(all(ctx[k]==v for k,v in dict(event_name="push",ref="refs/heads/"+P["branch"],run_attempt=1,actor_id=P["actor_id"],triggering_actor_id=P["actor_id"],repository_id=P["repository_id"],forced=False,created=False,deleted=False,before=install,after=probe).items()))
    return read,probe
def require_real_probe(probe):
    runs=js("actions/runs?head_sha="+probe+"&event=push&per_page=100");need(runs["total_count"]==len(runs["workflow_runs"])==1)
    run=runs["workflow_runs"][0]
    need(run["head_sha"]==probe and run["head_branch"]==P["branch"] and run["path"]==WF and run["event"]=="push" and run["conclusion"]=="success" and run["status"]=="completed" and run["run_attempt"]==1 and run["repository"]["id"]==run["head_repository"]["id"]==P["repository_id"])
    jobs=js("actions/runs/"+str(run["id"])+"/attempts/1/jobs?per_page=100")["jobs"];jj={j["name"]:j for j in jobs}
    need(len(jj)==len(jobs)==2 and jj["rehearsal"]["conclusion"]=="success" and jj["two_archives"]["conclusion"]=="skipped")
    step=[s for s in jj["rehearsal"]["steps"] if s["name"]=="Prove the isolated source-link audit"]
    need(len(step)==1 and step[0]["conclusion"]=="success" and step[0]["status"]=="completed")
class NoFollow(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kw):return None
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoFollow())
def url_read(url,headers,n,redirect=False):
    req=urllib.request.Request(url,headers=headers)
    try: reply=opener.open(req,timeout=30)
    except urllib.error.HTTPError as exc:
        if not redirect or exc.code!=302:raise
        location=exc.headers.get("Location");exc.close();q=urllib.parse.urlsplit(location)
        need(q.scheme=="https" and q.username is None and q.password is None and q.port in (None,443) and not q.fragment and q.hostname is not None)
        need(bool(re.fullmatch(r"[a-zA-Z0-9-]+\.blob\.core\.windows\.net|[a-zA-Z0-9.-]+\.actions\.githubusercontent\.com",q.hostname)))
        return url_read(location,{"Accept":"application/octet-stream","User-Agent":"fixed-three-pair-read"},n,False)
    with reply:
        need(reply.status==200)
        cl=reply.headers.get("Content-Length");need(cl is None or 0<int(cl)<=n)
        body=reply.read(n+1);need(0<len(body)<=n and (cl is None or len(body)==int(cl)));return body
def api(path,n=1<<20,blob=False):
    need(path.startswith(("actions/","git/","contents/")) and not path.startswith("//"))
    tok=os.environ["GH_READ"];need(tok and "\n" not in tok)
    return url_read("https://api.github.com/repos/"+P["repository"]+"/"+path,
      {"Authorization":"Bearer "+tok,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","User-Agent":"fixed-three-pair-read"},n,redirect=blob)
def js(path):return json.loads(api(path))
def src(path,ref):
    j=js("contents/"+path+"?ref="+ref);need(j.get("encoding")=="base64" and j.get("type")=="file" and j["path"]==path)
    b=base64.b64decode(j["content"]);need(gitoid(b)==j["sha"]);return j["sha"],b
def assert_current():
    now=js("git/ref/heads/"+P["branch"]);need(now["ref"]=="refs/heads/"+P["branch"] and now["object"]["sha"]==os.environ["GITHUB_SHA"])
def prepare():
    reading,probe=event_gate();assert_current()
    if reading:require_real_probe(probe)
    R.mkdir(mode=0o700,exist_ok=False);c=R/"code";c.mkdir(mode=0o755)
    for name in SOURCE:
        need((HERE/name).is_file() and not (HERE/name).is_symlink());shutil.copyfile(HERE/name,c/name)
    for name,oid in P["reuse_blobs"].items():
        pin(OLD/name,oid);alias={"archive_inner.py":"prior_io.py"}.get(name,name);shutil.copyfile(OLD/name,c/alias)
    for name,oid in P["dependencies"].items():
        sh,b=src("research/rca_evidence/accounting/"+name,P["base_source"]);need(sh==oid);(c/name).write_bytes(b)
    y=url_read(P["wheel"],{"User-Agent":"fixed-audit-dependency"},4<<20);need(digest(y)==P["wheel_sha256"])
    (c/"yaml").mkdir()
    with zipfile.ZipFile(io.BytesIO(y)) as z:
        for m in z.infolist():
            if not re.fullmatch(r"yaml/[A-Za-z_][A-Za-z_0-9]*\.py",m.filename):continue
            need(0<m.file_size<=200000 and not(c/m.filename).exists());(c/m.filename).write_bytes(z.read(m))
    need((c/"yaml/__init__.py").is_file())
    cmd(["docker","pull","--platform","linux/amd64",IM],limit=1<<20)
    need(cmd(["docker","image","inspect","--format","{{.Id}}",IM]).decode().strip()==P["image_id"])
    for p in c.rglob("*"):p.chmod(0o555 if p.is_dir() else 0o444)
    c.chmod(0o555)
    need(box("probe",b"")==b"probe-ok")
    print("AUDIT2_PROBE_PUBLIC synthetic_two_pairs_only: 4 complete arms, 44 synthetic steps; native normalization and reject/secret controls passed.",flush=True)
def fetch_two():
    reading,probe=event_gate();need(reading);assert_current();require_real_probe(probe);d=R/"cipher";d.mkdir(mode=0o755,exist_ok=False); ws=P["source_workflow"]
    for row in P["study"]:
        sh=row["run_head"]; rid=row["run"]; aid=row["artifact"]
        qualify(P,row,js("actions/runs/"+str(rid)),js("actions/artifacts/"+str(aid)))
        p=".github/rca-accounting/v2/validation/plans/"+row["branch_plan"]+".json"
        oid,plan=src(p,sh);link_plan(P,row,p,oid,plan)
        wo,_=src(ws,sh);_,marker=src(".github/rca-accounting/v2/validation/live-request.json",sh);parents=js("git/commits/"+sh)["parents"]
        link_trigger(P,row,marker,wo,[p["sha"] for p in parents]);body=api("actions/artifacts/"+str(aid)+"/zip",row["size"],True);artifact_bytes(row,body)
        out=d/(str(row["ordinal"])+".zip");out.write_bytes(body);out.chmod(0o444)
    d.chmod(0o555)
def box(op,stdin):
    # No trace text reaches Actions log streams: Docker CLI's stdio is explicitly private and capped.
    need(op in ("probe","read","publish"))
    name="twopair-"+os.environ["GITHUB_RUN_ID"]+"-"+op; need(re.fullmatch(r"twopair-[0-9]+-(probe|read|publish)",name) is not None)
    mounts=[(str(R/"code"),"/audit")]+([(str(R/"cipher"),"/cipher")] if op=="read" else [])
    opts=["--platform","linux/amd64","--name",name,"--network","none","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges:true","--user","65534:65534","--pids-limit","32","--memory","1344m","--memory-swap","1344m","--log-driver","none","--ulimit","core=0:0","--tmpfs","/tmp:rw,noexec,nosuid,nodev,size=288m,mode=1777","--workdir","/","-i"]
    for path,dst in mounts:opts+=["--mount","type=bind,source="+path+",target="+dst+",readonly,bind-propagation=rprivate"]
    ck=["docker","create",*opts,IM,"/usr/local/bin/python","-I","-S","-B","/audit/archive_inner.py",op]
    created=False
    try:
        cmd(ck);created=True
        spec=json.loads(cmd(["docker","inspect",name]))[0];h=spec["HostConfig"];cfg=spec["Config"]
        need(h["NetworkMode"]=="none" and h["ReadonlyRootfs"] is True and h["LogConfig"]["Type"]=="none" and h["Privileged"] is False and set(h["CapDrop"])=={"ALL"} and not h["CapAdd"] and cfg["User"]=="65534:65534" and "no-new-privileges:true" in h["SecurityOpt"])
        need(spec["Image"]==P["image_id"] and all(not m["RW"] for m in spec["Mounts"] if m["Type"]=="bind") and {(m["Source"],m["Destination"]) for m in spec["Mounts"] if m["Type"]=="bind"}==set(mounts))
        need(all(m["Type"] in ("bind","tmpfs") for m in spec["Mounts"]) and h["PidsLimit"]==32 and h["Memory"]==h["MemorySwap"]==1344*1024*1024)
        def cap():resource.setrlimit(resource.RLIMIT_FSIZE,(100001,100001))
        with tempfile.TemporaryFile(dir="/dev/shm") as out:
            r=subprocess.run(["docker","start","-a","-i",name],input=stdin,stdout=out,stderr=subprocess.DEVNULL,env={"PATH":os.defpath},preexec_fn=cap,timeout=190)
            need(r.returncode==0 and cmd(["docker","inspect","--format","{{.State.ExitCode}}",name]).strip()==b"0")
            need(0<out.tell()<=100000);out.seek(0);return out.read(100001)
    finally:
        if created:subprocess.run(["docker","rm","-f",name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env={"PATH":os.defpath},timeout=10)
def read_publish():
    reading,_=event_gate();need(reading)
    secret=os.environ.pop("AUDIT_PASS","").encode();need(1<=len(secret)<=4096 and b"\n" not in secret and b"\0" not in secret)
    raw=box("read",secret);del secret
    safe=box("publish",raw);del raw
    need(len(safe)<100000 and b"\n" not in safe and b"`" not in safe and b"<" not in safe and b">" not in safe)
    sys.stdout.buffer.write(b"AUDIT2_PUBLIC "+safe+b"\n");sys.stdout.buffer.flush()
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="ascii") as f:
        f.write("Anonymous fixed two-pair follow-up (unavailable = not evidence).\n\n```json\n"+safe.decode("ascii")+"\n```\n")
if __name__=="__main__":
    try:
        op=sys.argv[1];need(op in ("prepare","fetch","report"));{"prepare":prepare,"fetch":fetch_two,"report":read_publish}[op]()
    except BaseException:
        os.write(2,b"Scoped archive audit unavailable; no raw diagnostics published.\n");os._exit(1)
