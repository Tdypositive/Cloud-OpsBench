"""All decisions freeze before evaluation. The only initial diagnostic read is GetAlerts."""
from collections import Counter,defaultdict
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace
import json
from cpu_source_pairs import ROOT, build_tool_registry, create_k8s_tools, SYSTEM_CONFIG
from source_view_controls import sources
from entry_source_probe import probe
from evidence_ledger import EvidenceLedger
from advisor_plan import admit_read_batch


def investigate(directory):
    registry=build_tool_registry(create_k8s_tools(str(directory),system="boutique",
                                                  fault_category=directory.parent.name))
    ledger=EvidenceLedger(SYSTEM_CONFIG["boutique"]["default_namespace"])
    def run(tool,args):
        try:
            with redirect_stdout(StringIO()):
                raw=registry[tool]._run(**args)
            error=None
        except (TypeError,ValueError,KeyError,OSError):
            raw,error="","unavailable"
        ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_name=tool,
            action_input=args,observation=str(raw),error=error))
    run("GetAlerts",{})
    state=probe(ledger)
    while state["status"]=="offer":
        offer=state["offer"]
        assert set(state["refs"])<={e["step"] for e in ledger.entries if e["status"]=="observed"}
        current,rejected=admit_read_batch([offer],ledger,registry)
        if rejected or len(current)!=1:
            state={"status":"not_admitted_"+offer["tool"]}
            break
        action,_=next(iter(current.values()))
        assert action.tool not in {e["tool"] for e in ledger.entries}
        run(action.tool,action.arguments)
        state=probe(ledger)
    calls=[e["tool"] for e in ledger.entries]
    app=next((e["args"]["app_name"] for e in ledger.entries if e["tool"]=="ListCodeFiles"),None)
    file=next((e["args"]["file_path"] for e in ledger.entries if e["tool"]=="GetSourceCode"
               and e["status"]=="observed"),None)
    return dict(calls=calls,app=app,file=file,status=state["status"])


def main():
    root=ROOT/"benchmark/boutique"
    frozen={p.parent:investigate(p.parent) for p in sorted(root.glob("*/*/tool_cache.json"))}
    assert len(frozen)==550
    base=defaultdict(set)
    for p in sorted((root/"performance").glob("*/tool_cache.json")):
        for key,text in sources(p.parent):
            base[key].add(text)
    totals=defaultdict(Counter)
    for p,r in frozen.items():
        family=p.parent.name
        stats=totals["code" if family=="codedefect" else "controls"]
        stats["cases"]+=1
        stats.update(r["calls"])
        stats[r["status"]]+=1
        if family!="codedefect":
            continue
        label=json.loads((ROOT/"process-label/boutique"/family/p.name/"milestone.json").read_text())["result"]
        target=label["fault_object"].split("/",1)[1]
        same=target==r["app"]
        stats["selected_correct"]+=same
        stats["selected_other"]+=bool(r["app"] and not same)
        changed={path for (a,path),text in sources(p) if a==target and len(base[a,path])==1
                 and text not in base[a,path]}
        assert changed
        hit=same and r["file"] in changed
        stats["changed_file"]+=hit
        stats["entry_cases"]+=r["status"]!="no_unique_entry"
        if r["status"]!="no_unique_entry":
            print("CASE",p.name,r["status"],int(same),int(hit))
    print("TOTAL",json.dumps(totals,sort_keys=True))


if __name__=="__main__":
    main()
