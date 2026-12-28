"""Offline only. Compare service timing leads, never assign a cause."""
from collections import Counter, defaultdict
from decimal import Decimal
import json
import re

from asrs_performance import _NUMBER, performance_context
from code_semantic_review import scoped_service_alerts
from local_source_audit import (ROOT, evaluate, investigate, sources, check,
    admit_read_batch, request_file, operation_terms, analyze)


def broad_shift(lines, app):
    rows=[s for s in lines if s.startswith("LATENCY_DEGRADATION [Slow Response] | ")]
    if len(rows)!=1:
        return False
    values={}
    last=None
    for part in rows[0].split(" | ")[1:]:
        peak=re.fullmatch(r"Peak=("+_NUMBER+r")ms",part)
        if peak and last is not None and Decimal(peak[1])>=last:
            last=None
            continue
        m=re.fullmatch(r"(?:"+re.escape(app)+r"-)?(p50|p90|p95|p99)latency: Normal=("
            +_NUMBER+r")ms -> Current=("+_NUMBER+r")ms \(\+[0-9]+(?:\.[0-9]+)?%\)",part)
        if not m or m[1] in values or not Decimal(m[3])>Decimal(m[2])>0:
            return False
        last=Decimal(m[3])
        values[m[1]]=last
    return "p50" in values and len(values)>1 and values["p50"]==min(values.values())


def probe(ledger,registry,run,state):
    d=evaluate(ledger,registry,run,state)
    if "previous" in d or "resource" in d["options"]:
        return d
    opts=d["options"]
    ref=opts.get("alert_ref")
    if not ref:
        return d
    names={r["target"][4:] for r in performance_context(ledger,observable=True)["rows"]
           if r["target"].startswith("app/") and "service_latency" in r["categories"]}
    shifted=[]
    d["latency_count"]=len(names)
    for name in sorted(names):
        scope=scoped_service_alerts(ledger.raw(ref),name)
        if scope and len(scope["rows"])==1 and broad_shift(scope["rows"][0][0]["evidence"],name):
            shifted.append(name)
    d["shift_count"]=len(shifted)
    if len(shifted)==1:
        d["shift"]=shifted[0]
    d["trials"]={}
    for app in sorted(set(shifted if len(shifted)==1 else []) | ({opts["latency"]} if "latency" in opts else set())):
        before=len(ledger.entries)
        record=d["trials"][app]={}
        def fetch(tool,args,basis):
            for e in ledger.entries:
                if e["tool"]==tool and e["args"]==args:
                    return e
            offer=check(tool,args,basis,"Inspect a request path for a fixed wait.",
                        "Aggregate latency does not show which function executed.")
            actions,rejected=admit_read_batch([offer],ledger,registry)
            if rejected or len(actions)!=1:
                return None
            action,_=next(iter(actions.values()))
            run(action.tool,action.arguments)
            return ledger.entries[-1]
        def read(row):
            if row and row["status"]=="observed" and not row.get("error"):
                return ledger.raw(row["step"])
        listing=fetch("ListCodeFiles",dict(app_name=app),ref)
        raw=read(listing)
        path=request_file(raw,app) if raw else None
        if path and path.endswith(".go"):
            source=read(fetch("GetSourceCode",dict(app_name=app,file_path=path),listing["step"]))
            if source:
                record.update(path=path,lines=analyze(source,operation_terms(raw,path),http_roots=True).get("SleepLines"))
        record["reads"]=len(ledger.entries)-before
    return d


def main():
    root=ROOT/"benchmark/boutique"
    frozen={p.parent:investigate(p.parent,"guarded",inspect=probe)
            for p in sorted(root.glob("*/*/tool_cache.json"))}
    assert len(frozen)==550
    ref=defaultdict(set)
    for p in sorted((root/"performance").glob("*/tool_cache.json")):
        for key,text in sources(p.parent):
            ref[key].add(text)
    totals=defaultdict(Counter)
    for p,r in frozen.items():
        d=r["inspection"]
        code=p.parent.name=="codedefect"
        group="code" if code else "controls"
        c=totals[group]
        c["cases"]+=1
        if code:
            label=json.loads((ROOT/"process-label/boutique/codedefect"/p.name/"milestone.json").read_text())["result"]
            target=label["fault_object"].split("/",1)[1]
            changes={path for (app,path),text in sources(p) if app==target and
                     len(ref[app,path])==1 and text not in ref[app,path]}
            assert changes
        if "previous" in d or "resource" in d["options"]:
            old=d.get("previous",{})
            if code:
                assert (old["app"] if old else d["options"]["resource"])==target
                assert changes.intersection([old.get("path"),old.get("read_file"),d.get("file"),d.get("helper")])
            c["prior"]+=1
            continue
        opts=d["options"]
        if code:
            cause=label["root_cause"]
            if cause=="code_artificial_delay" and not d.get("trials"):
                print("UNRESOLVED",p.name,d.get("latency_count"),d.get("shift_count"),opts.get("entry")==target)
            gaps=totals[cause]
            gaps["cases"]+=1
            gaps["entry"]+="entry" in opts
            gaps["entry_correct"]+=opts.get("entry")==target
        for key,app in (("single",opts.get("latency")),("shift",d.get("shift")),
                        ("combined",opts.get("latency") or d.get("shift"))):
            if not app:
                continue
            trial=d["trials"][app]
            t=totals[group+"_"+key]
            t["selected"]+=1
            t["reads"]+=trial["reads"]
            t["files"]+=bool(trial.get("path"))
            cue=bool(trial.get("lines"))
            t["cue"]+=cue
            if code:
                hit=app==target and trial.get("path") in changes
                t["hit"]+=hit
                t["consistent"]+=hit and cue and cause=="code_artificial_delay"
                print("DELAY",key,p.name,cause,hit,trial)
    print("TOTAL",json.dumps(totals,sort_keys=True))
    assert totals["code"]["prior"]==53 and totals["controls"]["cases"]==452


if __name__=="__main__":
    main()
