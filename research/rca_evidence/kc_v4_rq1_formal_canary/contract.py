"""Synthetic interface only; no existing plan registration, funding or release credentials."""
import hashlib,json,os,sys,re,stat
from pathlib import Path

ROOT=Path(__file__).resolve().parent
ROLES=("A0","K0","KC-parent")
MODEL="qwen3.8-flash"
ENDPOINT="https://rq1-offline-native.invalid/v1"
BASE="e8ed7bcee563454f44bcb3256a5bc127307006bd"
CASE="opaque-invented-canary-0001"
NAMESPACE="fiction"

def need(ok,msg):
    if not ok:raise ValueError(msg)

def canonical(x):return (json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)+"\n").encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def dig(x):return sha(canonical(x))
def raw_bytes(x):return json.dumps(x,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
def pairs(z):
    d={}
    for k,v in z:
        need(k not in d,"duplicate JSON key");d[k]=v
    return d
def unpack(b):
    return json.loads(b,object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in ()).throw(ValueError("nonfinite JSON")))
PROFILE="rq1-source-triple-canary-v1"
PROFILES={"fictitious-A":"startup","fictitious-B":"codedefect"}
CATEGORIES={v:k for k,v in PROFILES.items()}
def allowed_path(k):
    return type(k)is str and ".." not in k.split("/") and "." not in k.split("/") and (k in ("metadata.json","tool_cache.json","raw_data/logs.json") or re.fullmatch(r"code/[a-z0-9-]+/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+",k))
def capture_manifest(path,pinned=None):
    need(path.is_dir() and not path.is_symlink(),"case root not regular")
    oracle=path.parent/".synthetic-sealed-input.json";need(oracle.is_file() and not oracle.is_symlink(),"missing private case manifest")
    m=unpack(oracle.read_bytes())
    need(set(m)=={"schema","regular_files","absent"} and type(m["schema"]) is int and m["schema"]==1 and (pinned is None or dig(m)==pinned),"changed approved manifest")
    files=m["regular_files"];absent=m["absent"]
    need(type(files)is dict and type(absent)is list and len(absent)==len(set(absent)) and set(absent).isdisjoint(files) and all(allowed_path(k) for k in [*files,*absent]) and {"metadata.json","tool_cache.json"}<=files.keys() and "raw_data/logs.json" in (files.keys()|set(absent)),"invalid manifest")
    seen={}
    for p in path.rglob("*"):
        st=p.lstat();need(not stat.S_ISLNK(st.st_mode),"symlink not allowed")
        if stat.S_ISDIR(st.st_mode):continue
        need(stat.S_ISREG(st.st_mode),"not regular");seen[p.relative_to(path).as_posix()]=(st.st_size,"100755" if st.st_mode&0o111 else "100644")
    # Validate *all* names and sizes first. Unexpected path is never opened.
    need(set(seen)==set(files),"unknown or missing source content")
    for k,(mode,n,git,full) in files.items():
        need(seen[k]==(n,mode) and type(n)is int and n>=0 and re.fullmatch("[0-9a-f]{40}",git) and re.fullmatch("[0-9a-f]{64}",full),"source metadata mismatch")
    def get(k):
        mode,n,git,full=files[k];z=(path/k).read_bytes()
        need(len(z)==n and sha(z)==full and hashlib.sha1(b"blob "+str(n).encode()+b"\0"+z).hexdigest()==git,"capture byte mismatch")
        return z
    # Resolve the *original* native recording key before opening any business source.
    # This fictional profile permits service frontend; other registered apps have no
    # synthetic files. Legitimate real services are outside this canary, not silently hidden.
    cache=unpack(get("tool_cache.json"));listed=set()
    for key,record in cache.items():
        if not key.startswith("ListCodeFiles:"):continue
        app=unpack(key.split(":",1)[1]).get("app_name")
        need(app=="frontend" and key=="ListCodeFiles:"+raw_bytes({"app_name":app}).decode() and isinstance(record,dict) and isinstance(record.get("files"),list),"unsupported synthetic code inventory")
        for item in record["files"]:
            rel="code/"+app+"/"+item["path"];need(allowed_path(rel) and rel not in listed,"unsupported/duplicate native code path");listed.add(rel)
    need(listed=={k for k in (files.keys()|set(absent)) if k.startswith("code/")},"private manifest and native visible source set disagree")
    for k in files:
        if k!="tool_cache.json":get(k)
    return m
def fingerprint(path,pinned=None):return dig(capture_manifest(path,pinned))
def native_profile(path):
    need(path.name=="90123456" and path.parent.parent.name=="boutique" and path.parent.name in CATEGORIES,"unregistered synthetic native profile")
    return CATEGORIES[path.parent.name]
def registry_digest(reg):
    from tools.cloudops import render_tools_description
    return dig({"physical_order":[(k,str(v.description),v.args_schema.model_json_schema() if v.args_schema else None) for k,v in reg.items()],"native_prompt":sha(render_tools_description(reg).encode())})
def registry_for(source,case):
    from episode import native_at
    n=native_at(source)
    return n.build_tool_registry(n.create_k8s_tools(str(case),system=n.TOOL_SYSTEM["boutique"],fault_category=PROFILES[native_profile(case)]))
def checked_closure(path):
    pins=unpack((ROOT/'source-closure.json').read_bytes())
    observed={str(p.relative_to(path)) for p in path.rglob("*") if p.is_file()}
    need(observed==set(pins) and all(not p.is_symlink() for p in path.rglob("*")),"unapproved file in materialized source closure")
    for k,(git,size,full) in pins.items():
        dest=path/k;need(not dest.is_symlink() and path in dest.resolve().parents,"source escape")
        b=dest.read_bytes();need(len(b)==size and sha(b)==full and hashlib.sha1(b"blob "+str(size).encode()+b"\0"+b).hexdigest()==git,"source byte mismatch")
    return dig(pins)
def adapter_digest():
    names=("contract.py","episode.py","worker.py","supervisor.py","score_after.py","ingress.py","contrasts.py","source-closure.json")
    return dig({k:sha((ROOT/k).read_bytes()) for k in names})
def bind(study,role):
    return dig([dig(study),study["case"],role])
def study_doc(source,case_root,*,source_commit,order,tools=8,calls=4,pinned_capture=None):
    closure=checked_closure(source)  # before importing source from this directory
    from importlib.metadata import version
    deps={"openai":"2.44.0","httpx":"0.28.1","pydantic":"2.13.4","pyyaml":"6.0.3","pydantic-core":"2.46.4","jiter":"0.21.0","httpcore":"1.0.9","anyio":"4.16.0","certifi":"2026.11.20","distro":"1.9.0","h11":"0.16.0","idna":"3.22","sniffio":"1.3.1","tqdm":"4.70.2","typing-extensions":"4.16.0","typing-inspection":"0.4.5","annotated-types":"0.8.0"}
    need(sys.version_info[:2]==(3,11) and all(version(k)==v for k,v in deps.items()),"unsupported local runtime")
    from research.rca_evidence.kc_v4_dev.native import K_TEXT
    capture=fingerprint(case_root,pinned_capture)
    m=unpack((case_root/"metadata.json").read_bytes());need(set(m)=={"namespace","query"} and all(type(v) is str and v for v in m.values()) and case_root.name=="90123456","input metadata")
    need(type(source_commit) is str and re.fullmatch("[0-9a-f]{40}",source_commit) and type(order) is list and len(order)==3 and set(order)==set(ROLES),"unapproved source/order")
    profile=native_profile(case_root);registry=registry_digest(registry_for(source,case_root))
    return {"domain":PROFILE,"node_profile":profile,"registry":registry,"case":CASE,"capture":capture,"namespace":m["namespace"],
            "source":source_commit,"closure":closure,"runtime_versions":dig(deps),"entry_points":adapter_digest(),"order":list(order),
            "score_profile":"official-top1-post-reap-v1","conditions":[{"arm":r,"knowledge":None if r=="A0" else sha(K_TEXT.encode()),"controller":r=="KC-parent","bridge":False,"handoff":False,"asrs":False} for r in ROLES],
            "limits":{"tools":tools,"models":calls,"arm":4000000,"batch":12000000},
            "model":{"model":MODEL,"temperature":0.0,"max_tokens":4096,"timeout":180,"retries":0}}
def verify_plan(study,source,case):
    expected=study_doc(source,case,source_commit=study["source"],order=study["order"],pinned_capture=study["capture"])
    need(canonical(study)==canonical(expected),"unknown plan, source, condition, setting, capability or limit")

def check_loaded(source):
    # Do not confuse a verified file on disk with a same-named module cached elsewhere.
    keys=set(unpack((ROOT/"source-closure.json").read_bytes()))
    for name,m in list(sys.modules.items()):
        f=getattr(m,"__file__",None)
        if not f:continue
        if (name.split(".")[0] in {"runtime","harness","tools","evaluation_utils","branch_ledger","branch_preflight","branch_guard","branch_opening","branch_failure_stage","github_branch_store","test_branch_ledger"}
            or name.startswith("research.rca_evidence.kc_v4_dev.")):
            p=Path(f).resolve()
            need(source in p.parents and p.relative_to(source).as_posix() in keys,"unverified loaded module: "+name)
