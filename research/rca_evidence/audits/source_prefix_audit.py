"""Fixed native snapshots, no labels. Compare pausing at a cue vs reading to end."""
from cpu_source_pairs import ROOT, observe, Counter, EvidenceLedger, performance_conditions, json
from cdea_source_effect_contrast import contrast_updates
from performance_semantic_review import prepare_packet
from performance_code_scope import ledger_source_scope
from types import SimpleNamespace


def simulate(full, candidate, info, target, reverse):
    sources=[s for s in full.steps if s.action_name=="GetSourceCode"]
    rest=[s for s in full.steps if s.action_name!="GetSourceCode"]
    if reverse:
        sources.reverse()
    counts=Counter(targets=1,files=len(sources))
    if not prepare_packet(full,candidate,info)["packet"]:
        counts["unready_full"]+=1
        return counts
    counts["ready_full"]+=1
    ledger=EvidenceLedger(full.namespace)
    delivered=set()
    def add(step):
        record=SimpleNamespace(**vars(step))
        record.step_id=len(ledger.steps)+1
        ledger.append(record)
    for s in rest:
        add(s)
    for idx,s in enumerate(sources):
        add(s)
        update=contrast_updates(ledger,range(1,len(ledger.steps)+1),
                                [dict(ref=len(ledger.steps))],delivered)
        if not any(row.get("clock_polling_review") for row in update["rows"]):
            continue
        counts["with_cue"]+=1
        if idx+1<len(sources):
            counts["paused"]+=1
            counts["deferred_files"]+=len(sources)-idx-1
            counts["deferred_chars"]+=sum(len(r.observation) for r in sources[idx+1:])
            assert ledger_source_scope(ledger,target[4:])["status"]=="partial_listed_sources_observed"
            c,i=performance_conditions(ledger,dict(root_cause="pod_cpu_overload",fault_object=target),
                                       observable=True)
            assert not prepare_packet(ledger,c,i)["packet"]
            counts["lost_readiness"]+=1
            for tail in sources[idx+1:]:
                add(tail)
            c,i=performance_conditions(ledger,dict(root_cause="pod_cpu_overload",fault_object=target),
                                       observable=True)
            assert prepare_packet(ledger,c,i)["packet"]
            counts["restored"]+=1
        break
    return counts


def main():
    totals={"sorted":Counter(),"reverse":Counter()}
    def inspect(*args):
        for name,counts in totals.items():
            counts.update(simulate(*args,reverse=name=="reverse"))
    for family in ("performance","codedefect"):
        for path in (ROOT/"benchmark/boutique"/family).glob("*/tool_cache.json"):
            list(observe(path.parent,inspect=inspect))
    print("PREFIX",json.dumps(totals,sort_keys=True))
    assert totals["sorted"]["targets"]==35


if __name__=="__main__":
    main()
