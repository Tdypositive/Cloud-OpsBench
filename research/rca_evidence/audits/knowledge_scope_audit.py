"""Compare declared vocabulary, snapshot dispatch and gate scope. Offline only."""
from collections import Counter, defaultdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters import engine, REPO, RESEARCH
from knowledge_path_audit import histories, replay, restore
from evidence_ledger import EvidenceLedger
from asrs_decision import decide
from asrs_bounded import graded_decide
from asrs_snapshot import evaluate_snapshot


def missing_bundles(rule, vocabulary):
    # Distinguish alternatives. One complete bundle is enough at the vocabulary level.
    missing = {}
    for axis in ("support","refute","attribution"):
        gaps = [sorted(set(b["requires"])-vocabulary) for b in rule[axis]]
        if not gaps or all(gaps):
            missing[axis] = gaps
    return missing


def catalog(rt, rules):
    data = json.loads((RESEARCH/"configs/evidence_rules.json").read_text())["rules"]
    tools = json.loads((RESEARCH/"configs/tool_capabilities.json").read_text())
    ids = {r["id"] for r in data}
    assert len(ids)==len(data) and ids
    vocab = {v for c in tools["checks"] for v in c["possible_outputs"]}
    for _ in range(len(tools["derived_information"])):
        vocab.update(d["output"] for d in tools["derived_information"]
                     if set(d["requires"])<=vocab)
    for rule in data:
        name = rule["id"]
        assert set(rule["competitors"])<=ids
        proposal = dict(root_cause=name,fault_object=rule["target"]+"/sample")
        c,info = evaluate_snapshot(EvidenceLedger("sample"),proposal,rt.component,rules,observable=True)
        assert not any(f.positive for f in (c.binding,c.mechanism,c.linkage))
        yield dict(id=name,validator=info["validator"],scope=info.get("link_scope"),
                   gaps=missing_bundles(rule,vocab),hints=sorted(rule["competitors"]),
                   family=sorted(info.get("known_rival_causes",[])))


def controls():
    from test_asrs_workload import WorkloadTest, SELECTOR, PORT, PROTOCOL
    for cause,kwargs in [(SELECTOR,dict(selector="role=other",endpoint="<none>")),
                         (PORT,dict(port=8081,endpoint="10.0.0.1:8081")),
                         (PROTOCOL,dict(proto="UDP"))]:
        for mode in ("no_owner","matched","mismatch"):
            t=WorkloadTest()
            t.setUp()
            t.append("pods",t.name,t.running)
            if mode!="no_owner":
                t.owners()
            t.service(**({} if mode=="matched" else kwargs))
            c,info=evaluate_snapshot(t.ledger,dict(root_cause=cause,fault_object="app/"+t.app),
                                     None,{},observable=True)
            strict=decide([c],scope="snapshot",proposed=c.identity,format_valid=True)
            local=graded_decide([(c,info)],proposed=c.identity,format_valid=True,observable=True)
            assert strict["decision"]!="accept" and c.conditions["X"]!="supported"
            assert (local["decision"]=="accept")== (mode=="mismatch" and cause!=PORT)
            print("CONTROL",cause,mode,local["terminal_status"],json.dumps(c.conditions))


def main():
    with TemporaryDirectory() as tmp, engine(REPO) as rt:
        from tools.cloudops import create_k8s_tools, build_tool_registry
        rules=rt.component.load_rules()
        mapping={r["id"]:r for r in catalog(rt,rules)}
        controls()
        root=Path(tmp)
        (root/"tool_cache.json").write_text("{}")
        registry=build_tool_registry(create_k8s_tools(str(root),system="boutique"))
        restore(root/"data",include=lambda p:p.name in {"trace.json","model.jsonl"})
        totals=Counter()
        stats=defaultdict(Counter)
        def observe(rows,top,action,gate):
            lead,detail=rows[0]
            assert lead.identity==top
            cause=top.partition("@")[0]
            strict=decide([c for c,_ in rows],scope="snapshot",proposed=top,
                          format_valid=True,next_action=action)
            status=gate["terminal_status"]
            for counter in (stats[cause],totals):
                counter["drafts"]+=1
                counter[status]+=1
                counter["strict_accept"]+=strict["decision"]=="accept"
                counter["graded_accept"]+=gate["decision"]=="accept"
                counter["different"]+=gate["decision"]!=strict["decision"]
                counter["accept_unknown_X"]+=gate["decision"]=="accept" and lead.conditions["X"]=="unknown"
                counter["link_supported"]+=lead.conditions["L"]=="supported"
            if gate["decision"]=="accept":
                print("ACCEPT",cause,status,detail.get("link_scope"),lead.conditions["X"].value)
        for ns,steps in histories(root/"data",totals):
            replay(rt.component,rules,ns,steps,registry,set(),set(mapping),observe_gate=observe)
        assert totals["drafts"] and sum(s["drafts"] for s in stats.values())==totals["drafts"]
        for name,r in sorted(mapping.items()):
            print("MAP",json.dumps(dict(r,history=stats.get(name,{})),sort_keys=True))
        print("TOTAL",json.dumps(dict(history=totals,
            outside_catalog=sum(s["drafts"] for k,s in stats.items() if k not in mapping),
            routes=Counter(r["validator"] for r in mapping.values()),
            gaps=Counter(k for r in mapping.values() for k in r["gaps"])),sort_keys=True))


if __name__=="__main__":
    main()
