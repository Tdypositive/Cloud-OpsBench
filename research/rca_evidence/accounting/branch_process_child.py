"""Locked read-only audit child; launches no model and imports no science, account, or official score code."""
import ctypes,errno,hashlib,json,os,resource,socket,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import forward_process as f
def limit():
    resource.setrlimit(resource.RLIMIT_CORE,(0,0));resource.setrlimit(resource.RLIMIT_AS,(512<<20,512<<20))
    resource.setrlimit(resource.RLIMIT_CPU,(10,12));resource.setrlimit(resource.RLIMIT_FSIZE,(16<<10,16<<10))
    # Local Ubuntu runner library; unsupported hosts silently lose only optional measurement.
    lib=ctypes.CDLL("libseccomp.so.2",use_errno=True)
    P=ctypes.c_void_p;U=ctypes.c_uint;I=ctypes.c_int
    lib.seccomp_init.argtypes=[U];lib.seccomp_init.restype=P
    lib.seccomp_rule_add.argtypes=[P,U,I,U];lib.seccomp_rule_add.restype=I
    lib.seccomp_syscall_resolve_name.argtypes=[ctypes.c_char_p];lib.seccomp_syscall_resolve_name.restype=I
    lib.seccomp_load.argtypes=[P];lib.seccomp_load.restype=I
    lib.seccomp_release.argtypes=[P]
    ctl=lib.seccomp_init(0x00050000|errno.EPERM)
    if not ctl:raise ValueError()
    # Listed calls permit anonymous compute and inherited read-only inputs. No file/path,
    # socket, ptrace, process launch, exec, io_uring, descriptor duplication, or remount calls.
    for name in "read write close brk mmap munmap mremap madvise mprotect clock_gettime futex rt_sigreturn rt_sigprocmask getpid gettid exit exit_group".split():
        nr=lib.seccomp_syscall_resolve_name(name.encode())
        if nr<0 or lib.seccomp_rule_add(ctl,0x7fff0000,nr,0)!=0:raise ValueError()
    if lib.seccomp_load(ctl)!=0:raise ValueError()
    lib.seccomp_release(ctl)
    for operation in (lambda:os.open("/dev/null",os.O_RDONLY),lambda:socket.socket()):
        try:operation()
        except PermissionError:continue
        raise ValueError()
def readfd(fd,size=None,stdin_limit=8192):
    if size is not None and not (type(fd)is int and fd>2 and type(size)is int and 0<size<=24<<20):raise ValueError()
    limit=size if size is not None else stdin_limit
    chunks=[];n=0
    while n<=limit:
        buf=os.read(fd,min(65536,limit+1-n))
        if not buf:break
        n+=len(buf);chunks.append(buf)
    if n>limit or size is not None and n!=size:raise ValueError()
    return b"".join(chunks)
def parse(raw):return json.loads(raw,object_pairs_hook=f.unique_json,parse_constant=invalid)
def invalid(*a):raise ValueError()
def project(k,x,scope=False,yielding=False):
    if k=="trace":
        fields=("step_id","action_type","action_name","action_input","observation","error","prompt","raw_model_output")
        if scope:fields+=("final_answer",)
        if yielding:fields+=("input_tokens","output_tokens")
        out={"case_id":x["case_id"],"metadata":{"model_name":x["metadata"]["model_name"]},"steps":[{y:s[y] for y in fields if y in s} for s in x["steps"]]}
        if yielding and "stop_reason" in x:out["stop_reason"]=x["stop_reason"]
        if scope:out.update({k:x[k] for k in ("stop_reason","final_answer") if k in x})
        return out
    if k=="execution":return {y:x[y] for y in ("plan_id","arm","cdea","asrs","fixture")}
    if k=="result":
        z={y:x[y] for y in ("case","asrs","cdea","model_calls","tools")}
        if scope:z.update({k:x[k] for k in ("status","predictions") if k in x})
        if z["cdea"]:
            e=x["online_evidence"];z["online_evidence"]={"state":{k:e["state"][k] for k in ("E","A")},"frames":[{"prefix":y["prefix"]} for y in e["frames"]]}
            if e.get("semantic_shadow") is not None:z["online_evidence"]["semantic_shadow"]={"frames":e["semantic_shadow"].get("frames")}
        if yielding:z["status"]=x.get("status")
        if yielding and z["cdea"]:
            ol=z["online_evidence"]
            for fr,source in zip(ol["frames"],e["frames"],strict=True):fr.update({k:source[k] for k in ("projection","mode","synthesis_handoff") if k in source})
            vals=e.get("interventions")
            if type(vals)is list:ol["interventions"]=[{k:y[k] for k in ("mode","tier","reason","witnesses","request_step","tool_calls_before","tool_calls_after") if k in y} if type(y)is dict else None for y in vals]
        return z
    if k=="requests" and yielding:
        q={y:x[y] for y in ("round","status","model","prompt","prompt_sha256","text","response_id") if y in x}
        u=x.get("usage");u=u if type(u)is dict else {}
        # Only named numeric worker SDK fields. Unknown, malformed or omitted is never zero.
        num=lambda t:t if type(t)is int and 0<=t<=2147483647 else None
        v={k:num(u.get(k)) for k in ("prompt_tokens","completion_tokens","total_tokens")}
        for k,n in (("completion_tokens_details","reasoning_tokens"),("prompt_tokens_details","cached_tokens")):
            obj=u.get(k);v[k]={n:num(obj.get(n))} if type(obj)is dict else {}
        q["usage"]=v;return q
    if k=="requests":return {y:x[y] for y in ("round","status","model","prompt","prompt_sha256","text") if y in x}
    if k=="advice":return [{y:s[y] for y in ("status","read") if y in s} for s in x]
    return x
def run():
    if set(os.environ)-{"LC_CTYPE"}:raise ValueError()
    scope=sys.argv[1:]==["--scope-contrast-v2"]
    yielding=sys.argv[1:]==["--yield-prerequisite-v1"]
    whole=sys.argv[1:]==["--whole-incident-v1"]
    typed_layout_v2=sys.argv[1:]==["--typed-source-sdk-layout-v2"]
    typed=typed_layout_v2 or sys.argv[1:]==["--typed-source-v1"]
    if sys.argv[1:] and not (scope or yielding or whole or typed):raise ValueError()
    if scope or yielding or whole or typed:
        # -I -S: no .pth scripts, remote modules, environment paths or user packages.
        # Preload only the existing workflow-pinned dependency from this interpreter.
        # No arm record, plan or caller payload has been opened at this point.
        from importlib.util import module_from_spec,spec_from_file_location
        pkg=Path(sys.executable).parent.parent/"lib"/("python%d.%d"%sys.version_info[:2])/"site-packages"/"yaml"
        spec=spec_from_file_location("yaml",pkg/"__init__.py",submodule_search_locations=[str(pkg)])
        y=module_from_spec(spec);sys.modules["yaml"]=y;spec.loader.exec_module(y)
        if y.__version__!="6.0.3":raise ValueError()
        import scope_contrast
        if yielding:import yield_probe
        if whole or typed:
            # Only these three deterministic previously reviewed projection helpers are loaded.
            # No archive host, case-history reader, old billing, evaluator or dataset is imported.
            import base64,binascii
            here=Path(__file__).resolve().parents[3]/".github/rca-audit/three-pair-v1"
            for name,sha in (("request_cost","b4330a98cc3809866637b9f7c283144ad6f9938c8cace922f36d42f19384cb5e"),
                ("declared_evidence","d48e1364a395e9f8517a8756307826ff568de08dfe0b60dada262d43d95a9406"),
                ("step_route","2453ca084e2e1e496dfb0b53d9f04c2ff4ecb0164ee51e6e8b96286d06780e61")):
                path=here/(name+".py");data=path.read_bytes()
                if hashlib.sha256(data).hexdigest()!=sha:raise ValueError()
                mod=module_from_spec(spec_from_file_location(name,path));sys.modules[name]=mod
                exec(compile(data,str(path),"exec"),mod.__dict__)
            if whole:import whole_probe
            if typed:import typed_source_probe
    limit();spec=parse(readfd(0,stdin_limit=32768 if scope else 8192));case=spec["case"];states={(case,a):v for a,v in spec["states"].items()};blobs={}
    for arm,allow in spec["input"].items():
        d={}
        try:
            for k,(fd,size) in allow.items():
                raw=readfd(fd,size)
                if k=="requests":d[k]=[project(k,parse(line),scope or whole or typed,yielding or whole or typed) for line in raw.splitlines() if line.strip()]
                else:
                    original=parse(raw);d[k]=project(k,original,scope or whole or typed,yielding or whole or typed)
                    if typed and k in ("result","execution"):
                        d[k].update({field:original[field] for field in ("query_identity_version","typed_source_version","cdea_policy_version") if field in original})
        except Exception:d={}
        blobs[(case,arm)]=d
    x=({"typed_source":typed_source_probe.summarize(spec["plan"],case,states,blobs,spec["model"],spec["typed_role"],layout_v2=typed_layout_v2)} if typed else
       {"whole_incident":whole_probe.summarize(spec["plan"],case,states,blobs,spec["model"])} if whole else
       f.summarize(spec["plan"],[case],states,blobs,spec["model"]))
    if scope:
        try:x["scope_contrast"]=scope_contrast.summarize(spec["plan"],[case],states,blobs,spec["model"],x,source_files=spec["source_files"])
        except Exception:x["scope_contrast"]={"status":"audit-unavailable","planned_pairs":1,"planned_arms":2}
    if yielding:
        try:x["yield_prerequisite"]=yield_probe.summarize(spec["plan"],case,states,blobs,spec["model"])
        except Exception:x["yield_prerequisite"]=yield_probe.blank()
    out=json.dumps(x,sort_keys=True,separators=(",",":")).encode()
    if len(out)>16384:raise ValueError()
    if os.write(1,out)!=len(out):raise ValueError()
if __name__=="__main__":
    try:run()
    except Exception:os._exit(2)
    os._exit(0)

