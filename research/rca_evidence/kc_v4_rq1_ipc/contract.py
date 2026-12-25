"""Synthetic interface only; no existing plan registration, funding or release credentials."""
import hashlib,json,os,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent
ROLES=("A0","K0","KC-parent")
MODEL="qwen3.8-flash"
ENDPOINT="https://rq1-offline-native.invalid/v1"
BASE="e8ed7bcee563454f44bcb3256a5bc127307006bd"
CASE="boutique/synthetic/90123456"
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
def fingerprint(path):
    names=("metadata.json","tool_cache.json","raw_data/logs.json")
    all_files={str(p.relative_to(path)) for p in path.rglob("*") if p.is_file()}
    need(all_files==set(names) and all(not p.is_symlink() for p in path.rglob("*")),"unapproved fixture path")
    return dig([(n,sha((path/n).read_bytes())) for n in names])
def checked_closure(path):
    pins=unpack((ROOT/'source-closure.json').read_bytes())
    observed={str(p.relative_to(path)) for p in path.rglob("*") if p.is_file()}
    need(observed==set(pins) and all(not p.is_symlink() for p in path.rglob("*")),"unapproved file in materialized source closure")
    for k,(git,size,full) in pins.items():
        dest=path/k;need(not dest.is_symlink() and path in dest.resolve().parents,"source escape")
        b=dest.read_bytes();need(len(b)==size and sha(b)==full and hashlib.sha1(b"blob "+str(size).encode()+b"\0"+b).hexdigest()==git,"source byte mismatch")
    return dig(pins)
def adapter_digest():
    names=("contract.py","episode.py","worker.py","supervisor.py","score_after.py","source-closure.json")
    return dig({k:sha((ROOT/k).read_bytes()) for k in names})
def bind(study,role):
    return dig([dig(study),study["case"],role])
def study_doc(source,case_root,*,tools=8,calls=4):
    closure=checked_closure(source)  # before importing source from this directory
    from importlib.metadata import version
    deps={"openai":"2.44.0","httpx":"0.28.1","pydantic":"2.13.4","pyyaml":"6.0.3","pydantic-core":"2.46.4","jiter":"0.21.0","httpcore":"1.0.9","anyio":"4.16.0","certifi":"2026.11.20","distro":"1.9.0","h11":"0.16.0","idna":"3.22","sniffio":"1.3.1","tqdm":"4.70.2","typing-extensions":"4.16.0","typing-inspection":"0.4.5","annotated-types":"0.8.0"}
    need(sys.version_info[:2]==(3,11) and all(version(k)==v for k,v in deps.items()),"unsupported local runtime")
    from research.rca_evidence.kc_v4_dev.native import K_TEXT
    m=unpack((case_root/"metadata.json").read_bytes());need(set(m)=={"namespace","query"} and all(type(v) is str and v for v in m.values()) and case_root.name==CASE.rsplit("/",1)[1],"input metadata")
    return {"domain":"offline-rq1-only-v1","case":CASE,"capture":fingerprint(case_root),"namespace":m["namespace"],
            "source":BASE,"closure":closure,"runtime_versions":dig(deps),"entry_points":adapter_digest(),"order":list(ROLES),
            "score_profile":"official-top1-post-reap-v1","conditions":[{"arm":r,"knowledge":None if r=="A0" else sha(K_TEXT.encode()),"controller":r=="KC-parent","bridge":False,"handoff":False,"asrs":False} for r in ROLES],
            "limits":{"tools":tools,"models":calls,"arm":4000000,"batch":12000000},
            "model":{"model":MODEL,"temperature":0.0,"max_tokens":4096,"timeout":180,"retries":0}}
def verify_plan(study,source,case):
    expected=study_doc(source,case)
    need(canonical(study)==canonical(expected),"unknown plan, source, condition, setting, capability or limit")

def check_loaded(source):
    # Do not confuse a verified file on disk with a same-named module cached elsewhere.
    keys=set(unpack((ROOT/"source-closure.json").read_bytes()))
    for name,m in list(sys.modules.items()):
        f=getattr(m,"__file__",None)
        if not f:continue
        if (name.split(".")[0] in {"runtime","harness","tools","evaluation_utils","branch_ledger","branch_guard","branch_opening","branch_failure_stage","github_branch_store","test_branch_ledger"}
            or name.startswith("research.rca_evidence.kc_v4_dev.")):
            p=Path(f).resolve()
            need(source in p.parents and p.relative_to(source).as_posix() in keys,"unverified loaded module: "+name)
