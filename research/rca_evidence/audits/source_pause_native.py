"""Scripted acquisition boundaries using native tools. No archived model output or labels."""
from collections import Counter, defaultdict
from source_view_controls import sources
from contextlib import redirect_stdout
from io import StringIO
import json
from unittest.mock import patch

import replay_link_context as h
from asrs_performance import alert_rows, scoped_positive_rows
from performance_code_scope import listed_paths
from source_polling import locations


def trial(rows,registry,mode):
    engines=[]
    original=h.NativeCDEA
    def build(*args):
        engine=original(*args)
        engine.source_batch_pause=mode
        engines.append(engine)
        return engine
    with patch.object(h,"NativeCDEA",build):
        result=h.replay(rows,registry,"boutique",True)
    ledger=engines[0].ledger
    paused=[r["source_batch_pause"] for r in engines[0].records if r.get("source_batch_pause")]
    sources=[e for e in ledger.entries if e["tool"]=="GetSourceCode" and e["status"]=="observed"]
    focus=rows[1]["args"]["app_name"]
    files=[e["args"]["file_path"] for e in sources if e["args"].get("app_name")==focus]
    signals=[e["step"] for e in sources if locations(dict(path=e["args"]["file_path"],
             ref=e["step"],text=ledger.raw(e["step"])))]
    return (files, bool(signals), bool(paused), any("clock_polling_review" in f["projection"]
            for f in ledger.frames), result["verdicts"])


def main():
    counts=Counter()
    reference=defaultdict(set)
    for p in sorted((h.ROOT/"benchmark/boutique/performance").glob("*/tool_cache.json")):
        for key,text in sources(p.parent):
            reference[key].add(text)
    coverage=Counter()
    for family in ("performance","codedefect"):
        for path in sorted((h.ROOT/"benchmark/boutique"/family).glob("*/tool_cache.json")):
            registry=h.build_tool_registry(h.create_k8s_tools(str(path.parent),system="boutique",
                                                            fault_category=family))
            def step(tool,**args):
                with redirect_stdout(StringIO()):
                    raw=registry[tool]._run(**args)
                return dict(tool_name=tool,args=args,output=raw)
            alerts=step("GetAlerts")
            raw=str(alerts["output"])
            targets={r["target"][4:] for r in alert_rows(raw) or scoped_positive_rows(raw) if r.get("cpu_signal")}
            if family=="codedefect":
                # Conditional test only: assume the app is already identified.
                # Never pass the causal label, changed path or peer version into the planner.
                label=json.loads((h.ROOT/"process-label/boutique"/family/path.parent.name/"milestone.json").read_text())["result"]
                target=label["fault_object"].split("/",1)[1]
                targets.add(target)
            for app in sorted(targets):
                try:
                    listing=step("ListCodeFiles",app_name=app)
                except (KeyError,ValueError,TypeError):
                    continue
                if not listed_paths(listing["output"],app):
                    continue
                cpu=any(a["target"]=="app/"+app and a.get("cpu_signal")
                        for a in alert_rows(raw) or scoped_positive_rows(raw))
                if cpu:
                    counts["targets"]+=1
                rows=[alerts,listing]
                control=trial(rows,registry,None)
                if not control[0]:
                    first=listed_paths(listing["output"],app)[0]
                    rows.append(step("GetSourceCode",app_name=app,file_path=first))
                    control=trial(rows,registry,None)
                    counts["explicit_first_file"]+=int(cpu)
                if family=="codedefect" and app==target:
                    changed={f for (a,f),text in sources(path.parent) if a==app and
                             len(reference[a,f])==1 and text not in reference[a,f]}
                    assert changed
                    coverage["cases"]+=1
                    coverage["default_missed"]+=not changed.issubset(control[0])
                if cpu:
                    counts["control_files"]+=len(control[0])
                    counts["control_cues"]+=control[1]
                for mode in ("one_file","polling"):
                    files,cue,paused,visible,verdicts=trial(rows,registry,mode)
                    if family=="codedefect" and app==target:
                        coverage[mode+"_missed"]+=not changed.issubset(files)
                        coverage[mode+"_new_miss"]+=bool(changed.issubset(control[0]) and not changed.issubset(files))
                    if not cpu:
                        continue
                    counts[mode+"_files"]+=len(files)
                    counts[mode+"_paused"]+=paused
                    counts[mode+"_cue_lost"]+=bool(control[1] and not cue)
                    counts[mode+"_shown"]+=visible
                    counts[mode+"_verdict_changes"]+=verdicts!=control[4]
                    if paused:
                        assert files==control[0][:len(files)]
                        if mode=="polling":
                            assert cue and visible
    print("NATIVE",json.dumps(counts,sort_keys=True))
    print("MATCHED",json.dumps(coverage,sort_keys=True))
    assert counts["targets"] and coverage["cases"]==98


if __name__=="__main__":
    main()
