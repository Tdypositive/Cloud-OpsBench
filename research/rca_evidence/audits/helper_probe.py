"""Offline source comparison. Static reachability is not execution or evidence of a leak."""
from collections import Counter,defaultdict
from functools import partial
from loop_probe import cues
from pathlib import PurePosixPath
import json
import os
import re
import subprocess

from rpc_pair_audit import ROOT, selective, investigate, sources, listed_paths, check, admit_read_batch
from asrs_code_defect import scoped_oom_observations
from observation_helpers import RESOURCE_NAME


def analyze(text,terms,extra="",*,http_roots=False):
    value=dict(Source=text,Terms=terms,Extra=extra)
    return json.loads(subprocess.run([os.environ["CALL_EXE"]]+(["--http-roots"] if http_roots else []),input=json.dumps(value).encode(),
        stdout=subprocess.PIPE,check=True,timeout=10).stdout)


def helper(source,paths,missing):
    parent=PurePosixPath(source).parent
    matches=set()
    for symbol in missing:
        words={s.lower() for s in re.findall("[A-Z]?[a-z]+|[A-Z]+",symbol) if len(s)>=4}
        for p in paths:
            f=PurePosixPath(p)
            if f.parent==parent and p!=source and f.suffix==".go" and words & set(f.stem.lower().split("_")):
                matches.add((p,symbol))
    return next(iter(matches)) if len(matches)==1 else None


def abnormal_pod(raw,app):
    lines=raw.strip().splitlines()
    if not lines or lines[0].split()!="NAME READY STATUS RESTARTS AGE LABELS".split():
        return None
    candidates=[]
    seen=set()
    for line in lines[1:]:
        fields=line.split()
        if len(fields)<6 or not re.fullmatch(RESOURCE_NAME,fields[0]) or fields[0] in seen:
            return None
        seen.add(fields[0])
        labels=[x[4:] for x in fields[-1].split(",") if x.startswith("app=")]
        if len(labels)>1:
            return None
        if labels==[app] and fields[2] in {"CrashLoopBackOff","OOMKilled","Error"}:
            candidates.append(fields[0])
    return candidates[0] if len(candidates)==1 else None


def inspect(ledger,registry,run,state,*,defer=False):
    if state["status"]!="observed":
        return None
    detail=selective(ledger,registry,run,state)
    caller=detail and detail["status"]=="caller"
    app=state["entry"] if caller else state["app"]
    ref=state["source_ref"]
    path=detail["path"] if caller else ledger.entries[ref-1]["args"]["file_path"]
    result=dict(app=app,path=path,additional=0,remaining=0)
    listing,=[e for e in ledger.entries if e["tool"]=="ListCodeFiles" and e["args"]==dict(app_name=app)]
    paths=listed_paths(ledger.raw(listing["step"]),app)
    result["remaining"]=len(paths)-1
    if (detail and detail["status"] in ("caller","server")) or not path.endswith(".go"):
        return result
    raw=ledger.raw(ref)
    terms=state["operation_terms"]
    info=analyze(raw,terms)
    selected=helper(path,paths,info["Missing"] or [])
    if not selected:
        return result
    other,symbol=selected
    result["lead"]=True
    # Reuse the prior file-local cue without consulting any peer or future read.
    # Only defer this optional expansion. No hypothesis is accepted or refuted.
    if defer and "read_like_call" in (cues({path:raw}) or set()):
        result["deferred"]=True
        return result
    def read(tool,args,basis):
        offer=check(tool,args,basis,"Check a possible operation or resource effect.",
                    "A static path or termination alone cannot isolate the initiating cause.")
        actions,rejected=admit_read_batch([offer],ledger,registry)
        if rejected or len(actions)!=1:
            return ""
        action,_=next(iter(actions.values()))
        run(action.tool,action.arguments)
        result["additional"]+=1
        e=ledger.entries[-1]
        return ledger.raw(e["step"]) if e["status"]=="observed" and not e["error"] else ""
    args=dict(namespace=ledger.namespace,resource_type="pods")
    table=read("GetResources",dict(args,show_labels=True),ref)
    pod=abnormal_pod(table,app)
    if not pod:
        return result
    read("DescribeResource",dict(args,name=pod),ledger.entries[-1]["step"])
    effects,conflicts=scoped_oom_observations(ledger,app)
    if not effects or conflicts:
        return result
    result["oom"]=True
    extra=read("GetSourceCode",dict(app_name=app,file_path=other),listing["step"])
    if extra:
        result["read_file"]=other
        pair=analyze(raw,terms,extra)
        if symbol in (pair["Linked"] or []):
            result["linked"]=True
            result["append_loop"]=bool(pair["AppendLines"])
    return result


def main():
    root=ROOT/"benchmark/boutique"
    frozen={p.parent:investigate(p.parent,"guarded",inspect=inspect)
            for p in sorted(root.glob("*/*/tool_cache.json"))}
    assert len(frozen)==550
    # Independent repeat of the full guarded acquisition for every triggered
    # prefix. The second arm cannot observe the first arm's tool responses.
    repeated={p:investigate(p,"guarded",inspect=partial(inspect,defer=True))
              for p,r in frozen.items() if r["inspection"] is not None}
    base=defaultdict(set)
    for p in sorted((root/"performance").glob("*/tool_cache.json")):
        for key,text in sources(p.parent):
            base[key].add(text)
    c=Counter()
    alternative=Counter()
    for p,r in frozen.items():
        detail=r["inspection"]
        if not detail:
            continue
        assert p.parent.name=="codedefect"
        label=json.loads((ROOT/"process-label/boutique"/p.parent.name/p.name/"milestone.json").read_text())["result"]
        target=label["fault_object"].split("/",1)[1]
        changed={path for (app,path),text in sources(p) if app==target and
                 len(base[app,path])==1 and text not in base[app,path]}
        assert changed
        same=target==detail["app"]
        hit=same and detail["path"] in changed
        added=same and detail.get("read_file") in changed
        c["selected"]+=1
        c["target_match"]+=same
        c["initial_file_match"]+=hit
        c["any_file_match"]+=hit or added
        c["extra_source_reads"]+=bool(detail.get("read_file"))
        c["extra_source_hits"]+=added
        for k in ("additional","remaining","lead","oom","linked","append_loop"):
            c[k]+=detail.get(k,0)
        other=repeated[p]["inspection"]
        assert (other["app"],other["path"])==(detail["app"],detail["path"])
        newhit=hit or (same and other.get("read_file") in changed)
        alternative["deferred"]+=other.get("deferred",False)
        alternative["any_file_match"]+=newhit
        alternative["lost_coverage"]+=bool((hit or added) and not newhit)
        alternative["extra_source_reads"]+=bool(other.get("read_file"))
        alternative["extra_source_hits"]+=bool(same and other.get("read_file") in changed)
        for k in ("additional","linked","oom","append_loop"):
            alternative[k]+=other.get(k,0)
        print("CASE",p.name,hit,added,detail["additional"],other["additional"],bool(detail.get("append_loop")))
    print("TOTAL",json.dumps(dict(full=c,defer_local=alternative),sort_keys=True))
    assert c["selected"]==16 and c["initial_file_match"]==15


if __name__=="__main__":
    main()
