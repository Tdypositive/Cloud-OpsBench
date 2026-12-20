"""Offline paired static evidence. The client location is selected only from observed inventory."""
from collections import Counter,defaultdict
import json
import os
import re
import subprocess
from entry_source_audit import ROOT, investigate, sources, admit_read_batch
from asrs_scheduling import check
from observation_helpers import decode_log
from performance_code_scope import listed_paths


def client_file(raw,app):
    allowed=listed_paths(raw,app)
    if not allowed:
        return None
    matches=[]
    for item in decode_log(raw)["files"]:
        description=item.get("description")
        if not isinstance(description,str):
            continue
        if (item["path"].endswith(".go") and re.search(r"\b(?:g?rpc)\b",description,re.I)
                and re.search(r"\b(?:clients?|wrappers?)\b",description,re.I)):
            matches.append(item["path"])
    return matches[0] if len(matches)==1 else None


def pair(ledger,registry,run,state):
    if state.get("status")!="observed":
        return None
    first=len(ledger.entries)
    def fetch(tool,args):
        anchor=("GetErrorLogs" if tool=="ListCodeFiles" else "ListCodeFiles")
        expected=(dict(namespace=ledger.namespace,service_name=entry) if anchor=="GetErrorLogs"
                  else dict(app_name=entry))
        refs=[r["step"] for r in ledger.entries if r["tool"]==anchor and r["args"]==expected
              and r["status"]=="observed" and not r.get("error")]
        if len(refs)!=1:
            return None
        offer=check(tool,args,refs[0],
            "Inspect the caller side of the observed operation.",
            "A static call site cannot establish execution or causal timing.")
        actions,rejected=admit_read_batch([offer],ledger,registry)
        if rejected or len(actions)!=1:
            return None
        action,_=next(iter(actions.values()))
        run(action.tool,action.arguments)
        row=ledger.entries[-1]
        return ledger.raw(row["step"]) if row["status"]=="observed" and not row["error"] else None
    entry=state["entry"]
    server=ledger.raw(state["source_ref"])
    result=dict(effect=state["target_effect"],status="no_unique_client")
    raw=fetch("ListCodeFiles",dict(app_name=entry))
    path=client_file(raw,entry)
    if not raw:
        result["status"]="listing_unavailable"
    if path:
        text=fetch("GetSourceCode",dict(app_name=entry,file_path=path))
        if not text:
            result["status"]="source_unavailable"
        if text:
            inputs=dict(Caller=text,Server=server,Terms=state["operation_terms"])
            link=json.loads(subprocess.run([os.environ["PAIR_EXE"]],input=json.dumps(inputs).encode(),
                stdout=subprocess.PIPE,check=True,timeout=10).stdout)
            result.update(status=link["Status"],path=path)
            if link["Status"] in ("caller","server"):
                witness,=link["Witnesses"]
                assert 0<witness["Line"]<witness["Use"]<=len(
                    (text if link["Status"]=="caller" else server).splitlines())
    result["reads"]=len(ledger.entries)-first
    return result


def selective(ledger,registry,run,state):
    if state.get("status")!="observed" or state["target_effect"]:
        return None
    return pair(ledger,registry,run,state)


def main():
    root=ROOT/"benchmark/boutique"
    frozen={p.parent:investigate(p.parent,"guarded",inspect=pair)
            for p in sorted(root.glob("*/*/tool_cache.json"))}
    conditional={p:investigate(p,"guarded",inspect=selective) for p in frozen}
    assert len(frozen)==550
    for p,r in frozen.items():
        other=conditional[p]
        assert {k:v for k,v in r.items() if k!="inspection"}=={k:v for k,v in other.items() if k!="inspection"}
        detail=r["inspection"]
        if detail and not detail["effect"]:
            assert other["inspection"]==detail
        else:
            assert other["inspection"] is None
    print("CHECK independent selective run",len(conditional),
          sum((r["inspection"] or {}).get("reads",0) for r in conditional.values()))
    base=defaultdict(set)
    for p in sorted((root/"performance").glob("*/tool_cache.json")):
        for key,text in sources(p.parent):
            base[key].add(text)
    groups=defaultdict(Counter)
    for p,r in frozen.items():
        detail=r["inspection"]
        if p.parent.name!="codedefect":
            assert not detail
            continue
        label=json.loads((ROOT/"process-label/boutique/codedefect"/p.name/"milestone.json").read_text())["result"]
        target=label["fault_object"].split("/",1)[1]
        if not detail:
            continue
        changed={path for (app,path),text in sources(p) if app==target and
                 len(base[app,path])==1 and text not in base[app,path]}
        assert changed
        for mode in ("downstream","all_pairs","unconfirmed_only"):
            c=groups[mode]
            c["selected"]+=1
            inspected={"all_pairs":detail,"unconfirmed_only":conditional[p]["inspection"],"downstream":None}[mode]
            caller=bool(inspected and inspected["status"]=="caller")
            app,file=(r["entry"],inspected["path"]) if caller else (r["app"],r["file"])
            c["additional_reads"]+=inspected["reads"] if inspected else 0
            c["changed_target"]+=caller
            c["target_match"]+=app==target
            c["file_match"]+=app==target and file in changed
            c["regression"]+=r["app"]==target and app!=target
            if inspected:
                c[inspected["status"]]+=1
        print("PAIR",p.name,detail["status"],detail["effect"],r["app"]==target)
    print("TOTAL",json.dumps(groups,sort_keys=True))
    assert groups["all_pairs"]["additional_reads"]>0
    assert groups["downstream"]["target_match"]==15 and groups["downstream"]["selected"]==16


if __name__=="__main__":
    main()
