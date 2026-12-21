"""Both alternatives on separate copies of identical evidence. No label access."""
from collections import Counter,defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from selection_funnel import audit
from adapters import engine,REPO
from knowledge_path_audit import restore,histories
from native_cdea_acquisition import NativeCDEA
from cdea_online_state import OnlineLedger
from score_frozen_gates import locate


def trial(cloned,registry,check):
    with redirect_stdout(StringIO()):
        raw=registry[check.tool]._run(**check.arguments)
    cloned.append(SimpleNamespace(step_id=-1,action_name=check.tool,
        action_input=check.arguments,observation=raw if isinstance(raw,str) else json.dumps(raw),error=None))
    effect=cloned.actions[-1]["effect"]
    facts=frozenset((r["candidate"],r["condition"],r["after"]) for r in effect["attributed"])
    return effect["outcome"],facts


def main():
    with TemporaryDirectory() as folder,engine(REPO) as rt:
        from tools.cloudops import create_k8s_tools,build_tool_registry
        root=Path(folder)
        (root/"tool_cache.json").write_text("{}")
        registry=build_tool_registry(create_k8s_tools(str(root),system="boutique"))
        restore(root/"data",include=lambda p:p.name in {"trace.json","model.jsonl","plan.json"})
        stats=defaultdict(Counter)
        cases=set()
        rules=rt.component.load_rules()
        for path,ns,steps in histories(root/"data",stats["archive"],include_path=True):
            case=locate(path)
            ledger=OnlineLedger(ns,rt.component,rules)
            agent=NativeCDEA(ledger,None,registry,rt.component,rules)
            prefix=[]
            def rebuild():
                copy=OnlineLedger(ns,rt.component,rules)
                for observation in prefix:
                    copy.append(SimpleNamespace(**observation))
                assert copy.state==ledger.state
                return copy
            def compare(checks,selected):
                if case is None:
                    stats["trial"]["unlinked"]+=1
                    return
                assert len(checks)==2
                left,right=sorted(checks,key=lambda c:c.signature!=selected)
                assert left.signature==selected and right.signature!=selected
                cases.add(case)
                reg=build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                                                         system="boutique",fault_category=case[0]))
                a,x=trial(rebuild(),reg,left)
                b,y=trial(rebuild(),reg,right)
                stats["trial"]["pairs"]+=1
                stats["outcomes"][a+" / "+b]+=1
                kind=("same_nonempty" if x and x==y else "both_empty" if not x and not y else
                      "selected_superset" if x>y else "other_superset" if y>x else "incomparable")
                stats["witness_sets"][kind]+=1
                stats["selected_tools"][left.tool]+=1
            for step in steps:
                if step["action_type"]=="tool":
                    prefix.append(step)
                    ledger.append(SimpleNamespace(**step))
                    audit(agent,stats,tie=compare)
        stats["trial"]["cases"]=len(cases)
        for key in ("tie_axes","tie_tools","tie_single_latest_ref","trial","selected_tools","outcomes","witness_sets"):
            print("FUNNEL",key,json.dumps(stats[key],sort_keys=True))
        assert stats["trial"]["pairs"]+stats["trial"]["unlinked"]==51


if __name__=="__main__":
    main()
