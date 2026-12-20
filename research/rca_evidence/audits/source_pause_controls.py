"""File-order stress test. Candidate selection never receives paired source or labels."""
from collections import Counter,defaultdict
from cpu_source_pairs import ROOT, observe, EvidenceLedger, json
from source_view_controls import sources
from source_batch_pause import pause_reason
from types import SimpleNamespace


def simulate(full,reverse):
    files=[s for s in full.steps if s.action_name=="GetSourceCode"]
    if reverse:
        files.reverse()
    ledger=EvidenceLedger(full.namespace)
    for step in full.steps:
        if step.action_name!="GetSourceCode":
            ledger.append(step)
    for idx,step in enumerate(files):
        row=SimpleNamespace(**vars(step))
        row.step_id=-(idx+1)
        ledger.append(row)
        if idx+1<len(files) and pause_reason(ledger,ledger.entries[-1],"polling"):
            return {s.action_input["file_path"] for s in files[idx+1:]}
    return set()


def main():
    base=defaultdict(set)
    root=ROOT/"benchmark/boutique"
    for p in sorted((root/"performance").glob("*/tool_cache.json")):
        for key,text in sources(p.parent):
            base[key].add(text)
    frozen={}
    for family in ("performance","codedefect"):
        for p in sorted((root/family).glob("*/tool_cache.json")):
            decisions={}
            def inspect(ledger,candidate,info,target):
                decisions[target.split("/",1)[1]]=[simulate(ledger,r) for r in (False,True)]
            list(observe(p.parent,inspect=inspect))
            # Fallback is complete acquisition if no positive scoped cue exists.
            observed=dict(sources(p.parent)) if family=="codedefect" else {}
            frozen[family,p.parent.name]=(decisions,observed)
    counts=[Counter(),Counter()]
    for (family,key),(decisions,observed) in frozen.items():
        for n,stats in enumerate(counts):
            stats["targets"]+=len(decisions)
            for groups in decisions.values():
                stats["paused"]+=bool(groups[n])
                stats["deferred"]+=len(groups[n])
                stats["performance_pauses"]+=bool(groups[n]) and family=="performance"
        if family!="codedefect":
            continue
        label=json.loads((ROOT/"process-label/boutique"/family/key/"milestone.json").read_text())["result"]
        app=label["fault_object"].split("/",1)[1]
        paths=sorted(k[1] for k in observed if k[0]==app)
        changed={f for f in paths if len(base[app,f])==1 and observed[app,f] not in base[app,f]}
        for n,stats in enumerate(counts):
            if not changed:
                stats["unmatched"]+=1
                continue
            stats["matched"]+=1
            stats["single_first_misses"]+=not changed.issubset({paths[-1 if n else 0]})
            stats["cue_misses"]+=bool(changed & decisions.get(app,[set(),set()])[n])
            stats["multi_file"]+=len(paths)>1
    print("ORDER",json.dumps(dict(sorted=counts[0],reverse=counts[1]),sort_keys=True))
    assert all(s["matched"]==98 for s in counts)


if __name__=="__main__":
    main()
