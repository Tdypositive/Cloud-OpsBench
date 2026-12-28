"""Independent evaluation of changed-line coverage. No paired data enters projection."""
from collections import Counter,defaultdict
from difflib import SequenceMatcher
from contextlib import redirect_stdout
from io import StringIO
from cpu_source_pairs import ROOT, build_tool_registry, create_k8s_tools, listed_paths, response_status
from tools.cloudops import BOUTIQUE_CODE_SERVICES
from repeated_source_views import MODES,project,read,json


def sources(directory):
    reg=build_tool_registry(create_k8s_tools(str(directory),system="boutique",fault_category=directory.parent.name))
    def call(tool,**args):
        try:
            with redirect_stdout(StringIO()):
                raw=reg[tool]._run(**args)
            return raw if isinstance(raw,str) and response_status(raw)=="observed" else ""
        except (KeyError,ValueError,TypeError,OSError):
            return ""
    for app in BOUTIQUE_CODE_SERVICES:
        for path in listed_paths(call("ListCodeFiles",app_name=app),app) or []:
            if not path.endswith(".go"):
                continue
            text=call("GetSourceCode",app_name=app,file_path=path)
            if text:
                yield (app,path),text


def main():
    baseline=defaultdict(set)
    root=ROOT/"benchmark/boutique"
    for case in sorted((root/"performance").glob("*/tool_cache.json")):
        for key,text in sources(case.parent):
            baseline[key].add(text)
    groups=defaultdict(Counter)
    for case in sorted((root/"codedefect").glob("*/tool_cache.json")):
        frozen={}
        for (app,path),text in sources(case.parent):
            item=dict(ref=-1,tool="GetSourceCode",arguments=dict(app_name=app,file_path=path),observation=text)
            frozen[app,path]=(text,project(item,"excerpt"),project(item,"layout"))
        label=read(ROOT/"process-label/boutique/codedefect"/case.parent.name/"milestone.json")["result"]
        stats=groups[label["root_cause"]]
        stats["cases"]+=1
        changed=hidden=layout_changed=0
        for key,(text,view,layout) in frozen.items():
            if "app/"+key[0]!=label["fault_object"] or len(baseline[key])!=1:
                continue
            original=next(iter(baseline[key]))
            if original==text:
                continue
            if "source_view" in layout:
                stats["layout_projected_files"]+=1
            else:
                stats["layout_full_files"]+=1
            projected=layout["observation"].split("\n")
            assert len(projected)==len(text.split("\n"))
            omit=view.get("source_view",{}).get("omitted_lines",[])
            lines=text.split("\n")
            for op,_,_,start,end in SequenceMatcher(None,original.split("\n"),lines,autojunk=False).get_opcodes():
                if op not in ("insert","replace"):
                    continue
                for i in range(start,end):
                    if lines[i].strip() and not lines[i].strip().startswith("//"):
                        changed+=1
                        layout_changed+=lines[i].lstrip(" \t")!=projected[i].lstrip(" \t")
                        hidden+=any(a<=i+1<=b for a,b in omit)
        stats["with_changed_go_lines"]+=bool(changed)
        stats["layout_changed"]+=bool(layout_changed)
        stats["some_hidden"]+=bool(hidden)
        stats["all_hidden"]+=bool(changed and changed==hidden)
    print("CONTROL",json.dumps(groups,sort_keys=True))


if __name__=="__main__":
    main()
