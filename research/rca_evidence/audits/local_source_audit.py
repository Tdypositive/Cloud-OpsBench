"""Freeze guarded and fallback acquisition before scoring the full snapshot."""
import json
from collections import Counter,defaultdict
from entry_source_audit import ROOT, investigate, sources, admit_read_batch
from helper_probe import inspect
from local_source_probe import leads,request_file,listed_paths
from source_polling import locations
from asrs_scheduling import check
from loop_probe import cues


def evaluate(ledger,registry,run,state):
    if state["status"]=="observed":
        return dict(previous=inspect(ledger,registry,run,state,defer=True))
    options=leads(ledger)
    before=len(ledger.entries)
    def fetch(tool,args,ref):
        offer=check(tool,args,ref,"Check a possible local request-processing effect.",
            "An inventory or static operation cannot establish incident execution.")
        actions,rejected=admit_read_batch([offer],ledger,registry)
        if rejected or len(actions)!=1:
            return None
        action,_=next(iter(actions.values()))
        run(action.tool,action.arguments)
        row=ledger.entries[-1]
        return ledger.raw(row["step"]) if row["status"]=="observed" and not row.get("error") else None
    app=options.get("resource")
    result=dict(options=options)
    if not app:
        return result
    listing=fetch("ListCodeFiles",dict(app_name=app),options["alert_ref"])
    file=request_file(listing,app)
    paths=listed_paths(listing,app)
    if paths:
        result["first"]=paths[0]
        result["available"]=len(paths)
    if file:
        raw=fetch("GetSourceCode",dict(app_name=app,file_path=file),ledger.entries[-1]["step"])
        if raw:
            result["file"]=file
            result["polling"]=bool(locations(dict(path=file,text=raw,ref=ledger.entries[-1]["step"])))
            result["reading"]="read_like_call" in (cues({file:raw}) or set())
    result["reads"]=len(ledger.entries)-before
    return result


def main():
    root=ROOT/"benchmark/boutique"
    frozen={p.parent:investigate(p.parent,"guarded",inspect=evaluate)
            for p in sorted(root.glob("*/*/tool_cache.json"))}
    assert len(frozen)==550
    reference=defaultdict(set)
    for p in sorted((root/"performance").glob("*/tool_cache.json")):
        for key,text in sources(p.parent):
            reference[key].add(text)
    counts=defaultdict(Counter)
    for p,r in frozen.items():
        f=p.parent.name
        d=r["inspection"]
        group="code" if f=="codedefect" else "controls"
        c=counts[group]
        c["cases"]+=1
        if f=="codedefect":
            label=json.loads((ROOT/"process-label/boutique"/f/p.name/"milestone.json").read_text())["result"]
            target=label["fault_object"].split("/",1)[1]
            changes={path for (app,path),text in sources(p) if app==target and
                     len(reference[app,path])==1 and text not in reference[app,path]}
            assert changes
        if "previous" in d:
            old=d["previous"]
            assert f=="codedefect" and old["app"]==target and changes.intersection([old["path"],old.get("read_file")])
            c["previous"]+=1
            continue
        opts=d["options"]
        c["remaining"]+=1
        c["extra_reads"]+=d.get("reads",0)
        if group=="code":
            counts["gaps"][r["status"]]+=1
        for key in ("entry","resource","latency"):
            if key in opts:
                c[key]+=1
                if group=="code":
                    c[key+"_match"]+=opts[key]==target
        if "resource" not in opts:
            continue
        c["files"]+=bool(d.get("file"))
        c["listed"]+=d.get("available",0)
        c["polling"]+=d.get("polling",False)
        c["reading"]+=d.get("reading",False)
        if group=="code":
            same=opts["resource"]==target
            hit=same and d.get("file") in changes
            c["first_hits"]+=same and d.get("first") in changes
            c["file_hits"]+=hit
            c["entry_resource"]+=opts.get("entry")==opts["resource"]
            c["no_entry_resource"]+="entry" not in opts
            print("LOCAL",p.name,label["root_cause"],opts["signals"],same,hit)
    print("TOTAL",json.dumps(counts,sort_keys=True))
    assert counts["code"]["previous"]==16 and counts["code"]["remaining"]==82


if __name__=="__main__":
    main()
