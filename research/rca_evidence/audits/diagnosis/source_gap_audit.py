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
from source_continuation import continuation
from cdea_diagnostic_goals import local_code_effect_scopes
from tools.cloudops import BOUTIQUE_CODE_SERVICES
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
    local=local_code_effect_scopes(l)
    return paths,dict(resume=continuation(l,app,local) if local and app not in local else None,scope=ledger_source_scope(l,app)["status"],binding=app_binding(l,app)[0].verdict,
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
        def compare(name):
            listing=step("ListCodeFiles",app_name=name)
            paths=listed_paths(listing["output"],name)
            rows=[step("GetAlerts"),listing]
            with patch("source_continuation.continuation",return_value=None):
                files,_=inspect(rows,registry,name)
            if not files:
                rows.append(step("GetSourceCode",app_name=name,file_path=paths[0]))
            with patch("source_continuation.continuation",return_value=None):
                before,_=inspect(rows,registry,name)
            after,detail=inspect(rows,registry,name)
            return before,after,detail
        before,after,detail=compare(app)
        changed={f for (a,f),text in sources(p.parent) if a==app and
                 len(base[a,f])==1 and text not in base[a,f]}
        assert changed
        totals["cases"]+=1
        totals["files_before"]+=len(before)
        totals["files_after"]+=len(after)
        totals["covered_before"]+=changed<=before
        totals["covered_after"]+=changed<=after
        totals["regression"]+=bool(changed<=before and not changed<=after)
        if not changed<=before:
            print("GAP",key,label["root_cause"],len(before),len(after),changed<=after)
        # A separate model input deliberately investigates another listed application.
        others=sorted(set(BOUTIQUE_CODE_SERVICES)-{app})
        other=others[int(key)%len(others)]
        old,new,_=compare(other)
        totals["other_cases"]+=1
        totals["other_extra_files"]+=len(new-old)
        totals["other_expanded"]+=bool(new-old)
    print("TOTAL",json.dumps(totals,sort_keys=True))
    assert totals["cases"]==98 and totals["covered_before"]==84 and not totals["regression"]


if __name__=="__main__":
    main()
