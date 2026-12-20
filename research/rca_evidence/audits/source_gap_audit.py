"""Conditional on an identified application. Score changed files only after selection."""
from collections import Counter,defaultdict
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch
import json
import replay_link_context as h
from source_view_controls import sources
from asrs_code_defect import app_binding, listed_source_inquiries
from cdea_diagnostic_goals import relevant_listed_sources, network_only_scopes
from code_semantic_review import effect_context
from performance_code_scope import listed_paths, ledger_source_scope


def inspect(rows,registry,app):
    instances=[]
    constructor=h.NativeCDEA
    def build(*args):
        engine=constructor(*args)
        instances.append(engine)
        return engine
    with patch.object(h,"NativeCDEA",build):
        result=h.replay(rows,registry,"boutique",True)
    engine,=instances
    l=engine.ledger
    listed=listed_source_inquiries(l)
    selected=relevant_listed_sources(l,listed)
    plan,_=engine._plan()
    paths={e["args"]["file_path"] for e in l.entries if e["tool"]=="GetSourceCode"
           and e["args"]["app_name"]==app and e["status"]=="observed"}
    return paths,dict(scope=ledger_source_scope(l,app)["status"],binding=app_binding(l,app)[0].verdict,
        effect=effect_context(l,app)["status"],listed=len(listed),kept=len(selected),
        network=app in network_only_scopes(l),modes=[f["mode"] for f in result["frames"]],
        automatic=[r["tool"]+":"+r["status"] for r in result["reads"]],
        status=[r.get("status") for r in engine.records],
        next_tools=sorted({c.tool for c in plan[1]}) if plan else [],
        candidates=len(result["verdicts"]))


def main():
    root=h.ROOT/"benchmark/boutique"
    base=defaultdict(set)
    for p in sorted((root/"performance").glob("*/tool_cache.json")):
        for key,text in sources(p.parent):
            base[key].add(text)
    totals=Counter()
    for p in sorted((root/"codedefect").glob("*/tool_cache.json")):
        key=p.parent.name
        label=json.loads((h.ROOT/"process-label/boutique/codedefect"/key/"milestone.json").read_text())["result"]
        app=label["fault_object"].split("/",1)[1]
        registry=h.build_tool_registry(h.create_k8s_tools(str(p.parent),system="boutique",fault_category="codedefect"))
        def step(tool,**args):
            with redirect_stdout(StringIO()):
                raw=registry[tool]._run(**args)
            return dict(tool_name=tool,args=args,output=raw)
        listing=step("ListCodeFiles",app_name=app)
        paths=listed_paths(listing["output"],app)
        rows=[step("GetAlerts"),listing]
        files,detail=inspect(rows,registry,app)
        if not files:
            rows.append(step("GetSourceCode",app_name=app,file_path=paths[0]))
            files,detail=inspect(rows,registry,app)
        changed={path for (a,path),text in sources(p.parent) if a==app and
                 len(base[a,path])==1 and text not in base[a,path]}
        assert changed and changed<=set(paths)
        totals["cases"]+=1
        totals["auto"]+=len(detail["automatic"])
        totals["files"]+=len(files)
        if changed<=files:
            totals["covered"]+=1
            continue
        for tool,args in [("GetAppYAML",dict(app_name=app)),("GetErrorLogs",dict(namespace="boutique",service_name=app))]:
            extra=step(tool,**args)
            if tool=="GetAppYAML":
                test=[rows[0],extra,*rows[1:]]
            else:
                test=[*rows,extra]
            observed,_=inspect(test,registry,app)
            detail[tool]=changed<=observed
        print("MISS",key,label["root_cause"],json.dumps(detail,sort_keys=True))
    print("TOTAL",json.dumps(totals,sort_keys=True))
    assert totals["cases"]==98


if __name__=="__main__":
    main()
