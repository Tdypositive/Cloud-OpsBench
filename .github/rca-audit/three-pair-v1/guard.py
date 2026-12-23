"""Design-only, pure metadata predicates. No network, subprocess, crypto or file I/O."""
from hashlib import sha256
import json
from types import MappingProxyType

class Reject(ValueError):
    def __init__(self): super().__init__("archive-audit-unavailable")

def need(b):
    if not b: raise Reject()

def same(a,b): return type(a) is type(b) and a==b

def eq(obj, required):
    need(type(obj) is dict and all(k in obj and same(obj[k],v) for k,v in required.items()))

def rows(policy,run_id,artifact_id):
    matches=[p for p in policy["study"] if same(p["run"],run_id) and same(p["artifact"],artifact_id)]
    need(len(matches)==1)
    return matches[0]

def qualify(policy, row, run, art):
    # These facts must be obtained from fixed same-repository, authenticated API endpoints,
    # independently of any contributor/marker. A correctly structured untrusted dict is NOT proof.
    need(same(row,rows(policy,row["run"],row["artifact"])))
    eq(run,{"id":row["run"],"event":"push","run_attempt":1,"workflow_id":policy["source_workflow_id"],
            "path":policy["source_workflow"],"head_branch":policy["branch"],"head_sha":row["run_head"],
            "status":"completed","conclusion":"success"})
    for k in ("repository","head_repository"):
        eq(run[k],{"id":policy["repository_id"],"full_name":policy["repository"]})
    eq(art,{"id":row["artifact"],"name":row["archive_name"],"size_in_bytes":row["size"],
            "digest":row["digest"],"expired":False})
    eq(art["workflow_run"],{"id":row["run"],"head_sha":row["run_head"],"head_branch":policy["branch"],
            "repository_id":policy["repository_id"],"head_repository_id":policy["repository_id"]})

def artifact_bytes(row, zip_bytes):
    need(type(zip_bytes) is bytes and len(zip_bytes)==row["size"] and
        "sha256:"+sha256(zip_bytes).hexdigest()==row["digest"])

def link_plan(policy,row,path,blob_id,raw):
    from hashlib import sha1
    expected=".github/rca-accounting/v2/validation/plans/"+row["branch_plan"]+".json"
    need(same(path,expected) and same(row["plan_blob"],blob_id) and type(raw) is bytes and len(raw)<=2**20
         and sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==blob_id)
    z=json.loads(raw); study=z["study"]
    eq(z,{"plan_id":row["branch_plan"],"kind":"native"})
    eq(study,{"plan_id":row["science_plan"],"code_revision":policy["base_source"],"model":"qwen3.8-flash","automatic_retries":0})
    order=(["native_cdea","native_baseline"] if row["ordinal"]==2 else ["native_baseline","native_cdea"])
    need(len(study["assignments"])==1)
    eq(study["assignments"][0],{"case":row["case"],"arms":order})
    for arm in order:eq(study["arm_flags"][arm],{"asrs":False})

def permitted_members(row):
    arms=("native_baseline","native_cdea")
    allow={}; required={}; forbidden=set()
    for arm in arms:
        base="v2-run/"+row["case"]+"/"+arm+"/"
        for name in ["trace.json","execution.json","result.json","model.jsonl"]+(["ledger.json","advice.json","observations.json"] if arm==arms[1] else []):
            allow[base+name]=(arm,name)
        slot=sha256((json.dumps([row["science_plan"],row["case"],arm],separators=(",",":"))+"\n").encode()).hexdigest()
        root="v2-run/native-arm-status/"+slot+"."
        for ext in ("started","complete"): required[root+ext]=0
        forbidden.add(root+"capped-before-send")
    return MappingProxyType(allow),MappingProxyType(required),frozenset(forbidden)

def scope_files(row,headers):
    # Metadata is from bounded streaming tar validation inside the closed runtime. No extraction.
    # Unknown payload bytes must not be delivered to any parser/worker; reject all non ordinary
    # members, links, unnormal paths and aliasing, including under nonselected directories.
    need(type(headers) is list and 0<len(headers)<=4096)
    allow,marks,forbidden=permitted_members(row); used=set(); got=set(); summed=total=0
    for path,kind,size in headers:
        need(type(path) is str and len(path)<=768 and path.isascii() and
             all(32 < ord(c) <127 for c in path) and "\\" not in path and ":" not in path)
        parts=path.split("/");need(parts[0]=="v2-run" and all(p not in ("",".","..") for p in parts))
        need(path not in used and path not in forbidden and kind in ("file","directory") and type(size) is int and size>=0)
        used.add(path);total+=size;need(total<=256*1024*1024)
        if kind=="directory": need(size==0 and path not in allow and path not in marks)
        if path in marks: need(kind=="file" and size==0);got.add(path)
        if path in allow:
            need(kind=="file" and 0<size<=24*1024*1024)
            summed+=size;need(summed<=96*1024*1024);got.add(path)
    need(got==set(allow)|set(marks))
    return tuple(allow)

def push(policy, context, before, after, base_parent, changed, expected_base, installation_files):
    # 'before','after' and base_parent are trusted Git objects, not marker claims. The secret stage
    # can never run based on these booleans alone: separate external approval and reviewed runtime
    # are required. Marker contains no filenames, run IDs, operator text or executable parameters.
    eq(context,{"event_name":"push","ref":"refs/heads/"+policy["branch"],"run_attempt":1,
                "actor_id":policy["actor_id"],"triggering_actor_id":policy["actor_id"],
                "repository_id":policy["repository_id"],"forced":False,"deleted":False,"created":False,
                "before":before["sha"],"after":after["sha"]})
    need(type(expected_base) is str and len(expected_base)==40 and
         len(before["parents"])==len(after["parents"])==1 and before["parents"][0]==expected_base==base_parent and
         after["parents"][0]==before["sha"] and sorted(before["diff"])==sorted(installation_files))
    need(changed==[["A",policy["trigger_path"]]] and not before["marker_present"] and after["marker_bytes"]==b'{"audit":"fixed-three-pair-v1","version":1}\n')

def link_trigger(policy,row,raw,workflow_blob,source_parent_oids):
    from hashlib import sha1
    need(type(raw) is bytes and len(raw)<=1024 and
         sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==row["live_blob"] and
         workflow_blob==policy["source_workflow_blob"] and source_parent_oids==[row["source_parent"]])
    marker=json.loads(raw)
    need(marker=={"schema":2,"mode":"live","owner":policy["branch"],"parent":row["source_parent"],
                  "plan":row["branch_plan"],"approval_sha256":row["approval_sha256"]})
