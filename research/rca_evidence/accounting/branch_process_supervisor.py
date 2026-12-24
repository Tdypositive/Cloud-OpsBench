"""Optional fresh-run measurement supervisor. No provider, billing client, scorer or archive inputs."""
import contextlib, hashlib, json, os, re, stat, subprocess, sys
from pathlib import Path
OPT="anonymous-existing-record-counters-v1"
YIELD_OPT="anonymous-optional-prerequisite-v1"
SCOPE_OPT="anonymous-current-scope-contrast-v2"
FLAGS=os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK
COMMON={"trace":"trace.json","execution":"execution.json","result":"result.json","requests":"model.jsonl"}
EXTRA={"ledger":"ledger.json","advice":"advice.json","observations":"observations.json"}
STATUS=("completed","unstarted","interrupted","capped_before_send","missing")
run_detached=subprocess.run
MAXFILE=24<<20;MAXTOTAL=96<<20;MAXOUT=16<<10
def need(value):
    if not value:raise ValueError("audit unavailable")
def fallback():
    # This opt-in contract is exactly one planned pair, never count missing data as zero executions.
    return {"status":"audit-unavailable","planned_pairs":1,"planned_arms":2}
def typed_role(wrap):
    if (wrap.get("registration_provenance") or {}).get("prospective_observer")!="anonymous-typed-source-paired-or-arm-v1":return None
    from typed_source_public import registration
    return registration(wrap,(wrap.get("study") or {}).get("code_revision"))
def typed_layout(wrap,role):
    if role is None:return False
    from typed_source_public import layout_v2_registered
    return layout_v2_registered(wrap,role)
def typed_fallback(role,v2=False):
    from typed_source_public import missing,version_report
    return {"typed_source":version_report(missing(role),v2)}
def eligible(wrap):
    p=wrap.get("registration_provenance",{})
    if p.get("prospective_observer")=="anonymous-typed-source-paired-or-arm-v1":return typed_role(wrap) is not None
    if p.get("prospective_observer")=="anonymous-whole-incident-paired-v1":
        from whole_public import enabled
        return enabled(wrap)
    return wrap.get("kind")=="native" and p.get("prospective_observer") in (OPT,SCOPE_OPT,YIELD_OPT)
def fresh(output):
    """The original workflow creates a private empty run directory before entering the live command."""
    fd=None
    try:
        fd=os.open(output,FLAGS|os.O_DIRECTORY);s=os.fstat(fd)
        need(s.st_uid==os.geteuid() and s.st_mode&0o077==0 and not os.listdir(fd))
        return fd
    except Exception:
        if fd is not None:os.close(fd)
        return None
def after(rootfd,wrap,output):
    role=typed_role(wrap)
    fallback_=lambda:typed_fallback(role,typed_layout(wrap,role)) if role is not None else fallback()
    if (wrap.get("registration_provenance") or {}).get("prospective_observer")=="anonymous-typed-source-paired-or-arm-v1" and role is None:
        if rootfd is not None:os.close(rootfd)
        return {"status":"audit-unavailable"}
    if rootfd is None:return fallback_()
    try:
        now=os.stat(output,follow_symlinks=False);was=os.fstat(rootfd)
        need(stat.S_ISDIR(now.st_mode) and (now.st_dev,now.st_ino)==(was.st_dev,was.st_ino))
        return _after(rootfd,wrap)
    except Exception:return fallback_()
    finally:os.close(rootfd)
def _after(rootfd,wrap):
    scope=(wrap.get("registration_provenance") or {}).get("prospective_observer")==SCOPE_OPT
    yielding=(wrap.get("registration_provenance") or {}).get("prospective_observer")==YIELD_OPT
    whole=False
    if (wrap.get("registration_provenance") or {}).get("prospective_observer")=="anonymous-whole-incident-paired-v1":
        from whole_public import enabled
        need(enabled(wrap));whole=True
    typed=typed_role(wrap)
    v2=typed_layout(wrap,typed)
    if (wrap.get("registration_provenance") or {}).get("prospective_observer")=="anonymous-typed-source-paired-or-arm-v1":need(typed is not None)
    science=wrap["study"];rows=science["assignments"];need(len(rows)==1);row=rows[0]
    case=row["case"];parts=case.split("/");arms=tuple(row["arms"])
    need(re.fullmatch(r"boutique/[a-z_]+/[0-9]+",case) and (arms==("native_cdea",) if typed in (1,2) else set(arms)=={"native_baseline","native_cdea"} and len(arms)==2) and science["stateful_cdea"] is True)
    need(all(not science["arm_flags"][a]["asrs"] for a in arms))
    plan=science["plan_id"];need(re.fullmatch("[0-9a-f]{64}",plan) and science["model"]=="qwen3.8-flash")
    state={};mapping={};faces=[];total=0;root=os.fstat(rootfd)
    with contextlib.ExitStack() as keep:
        def op(base,name,dir_=False):
            need(name not in (".","..","") and "/" not in name)
            f=os.open(name,FLAGS|(os.O_DIRECTORY if dir_ else 0),dir_fd=base);keep.callback(os.close,f);s=os.fstat(f)
            need(s.st_uid==root.st_uid and s.st_dev==root.st_dev)
            if dir_:need(stat.S_ISDIR(s.st_mode))
            else:need(stat.S_ISREG(s.st_mode) and s.st_nlink==1)
            return f,s
        statfd,_=op(rootfd,"native-arm-status",True)
        for arm in arms:
            slot=hashlib.sha256((json.dumps([plan,case,arm],ensure_ascii=True,separators=(",",":"))+"\n").encode()).hexdigest()
            flags=[]
            for ext in ("started","complete","capped-before-send"):
                try:_,marker=op(statfd,slot+"."+ext);need(marker.st_size==0);flags.append(True)
                except FileNotFoundError:flags.append(False)
            start,done,cap=flags
            need(not((done or cap) and not start or done and cap))
            state[arm]="completed" if done else "capped_before_send" if cap else "interrupted" if start else "unstarted"
            if not done:continue
            base=rootfd
            for part in [*parts,arm]:base,_=op(base,part,True)
            mapping[arm]={}
            for key,filename in (COMMON|(EXTRA if arm=="native_cdea" else {})).items():
                f,s=op(base,filename)
                need(s.st_size>0 and s.st_size<=MAXFILE)
                total+=s.st_size;need(total<=MAXTOTAL)
                faces.append(f);mapping[arm][key]=[f,s.st_size]
        env={};spec={"case":case,"model":science["model"],"plan":plan,"states":state,"input":mapping}
        if typed is not None:spec["typed_role"]=typed
        if scope:
            # Frozen native assignment only. No label, case-cache or metadata hash and no new file access.
            index={}
            for k,h in row["files"].items():
                if not k.startswith("code/"):continue
                parts=k.split("/")
                need(len(parts)>=3 and all(part not in ("",".","..") and re.fullmatch(r"[a-zA-Z0-9_.+@-]{1,128}",part) for part in parts) and len(k)<=512 and re.fullmatch("[0-9a-f]{64}",h))
                index[k]=h
            need(len(index)<=128);spec["source_files"]=index
            need(len(json.dumps(spec).encode())<=32768)
        # No regular output file. Only an anonymous, size-capped stdout and strictly numbered read-only descriptors.
        out=os.memfd_create("aggregate",os.MFD_CLOEXEC);keep.callback(os.close,out)
        proc=run_detached([sys.executable,"-I","-B","-S",str(Path(__file__).with_name("branch_process_child.py").resolve())]+(["--scope-contrast-v2"] if scope else ["--yield-prerequisite-v1"] if yielding else ["--whole-incident-v1"] if whole else ["--typed-source-sdk-layout-v2"] if v2 else ["--typed-source-v1"] if typed is not None else []),input=json.dumps(spec).encode(),env=env,cwd="/",stdout=out,stderr=subprocess.DEVNULL,pass_fds=tuple(faces),close_fds=True,timeout=18)
        need(proc.returncode==0 and 0<os.fstat(out).st_size<=MAXOUT);data=os.pread(out,MAXOUT,0)
        from forward_public import validate_public
        obj=json.loads(data,object_pairs_hook=_unique)
        states={(case,a):state[a] for a in arms}
        if typed is not None:
            from typed_source_public import validate
            need(type(obj)is dict and set(obj)=={"typed_source"} and validate(obj["typed_source"],typed,state,layout_v2=v2) is True)
            return obj
        if whole:
            from whole_public import validate
            need(type(obj)is dict and set(obj)=={"whole_incident"} and validate(obj["whole_incident"],state) is True)
            return obj
        extra=obj.pop("scope_contrast",None) if scope else None
        y=obj.pop("yield_prerequisite",None) if yielding else None
        checked=validate_public(obj,[case],states)
        need(checked is True or checked==obj)
        if scope:
            try:
                from scope_public import validate_public as validate_scope
                need(validate_scope(extra,[case],states) is True)
            except Exception:extra={"status":"audit-unavailable","planned_pairs":1,"planned_arms":2}
            obj["scope_contrast"]=extra
        if yielding:
            from yield_public import blank,validate
            try:need(validate(y) is True)
            except Exception:y=blank()
            obj["yield_prerequisite"]=y
        return obj
def _unique(pairs):
    out={}
    for k,v in pairs:
        need(k not in out);out[k]=v
    return out

