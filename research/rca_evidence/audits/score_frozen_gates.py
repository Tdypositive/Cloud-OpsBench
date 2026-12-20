"""Freeze historical draft gates before joining development labels. No live tools."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from adapters import REPO, engine
from knowledge_path_audit import histories, replay, restore
from asrs_decision import decide


def freeze(root, rt):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    rules = rt.component.load_rules()
    (root/"tool_cache.json").write_text("{}")
    registry = build_tool_registry(create_k8s_tools(str(root), system="boutique"))
    restore(root/"data", include=lambda p:p.name in {"trace.json","model.jsonl"})
    stats = Counter()
    frozen = []
    for path, ns, steps in histories(root/"data",stats,include_path=True):
        drafts = [s["action_input"]["top_3_predictions"] for s in steps if s["action_type"]=="submit"]
        results = []
        def observe(rows, top, action, gate):
            c, info = rows[0]
            assert top == c.identity
            strict = decide([v for v,_ in rows], scope="snapshot", proposed=top,
                            format_valid=True, next_action=action)
            results.append(dict(status=gate["terminal_status"],strict=strict["decision"],
                                verdicts="".join(c.conditions[k].value[0] for k in "BMLX"),
                                validator=info["validator"],top=top))
        replay(rt.component,rules,ns,steps,registry,set(),set(),observe_gate=observe)
        assert len(results)==len(drafts)<=1
        if results:
            first=drafts[0][0]
            assert results[0]["top"]==first["root_cause"]+"@"+first["fault_object"]
            frozen.append(dict(path=str(path.relative_to(root/"data")),draft=drafts[0],**results[0]))
    assert stats["traces"]==112 and len(frozen)==107
    assert Counter(r["status"] for r in frozen)==dict(resolved_observable_local=9,need_more_evidence=91,stalled=7)
    assert not any(r["strict"]=="accept" for r in frozen)
    return json.dumps(frozen,sort_keys=True,ensure_ascii=False).encode()


def locate(path):
    group=path.parent.parent
    match=re.fullmatch(r"boutique_([a-z]+)_([0-9]+)",group.name)
    if match:
        return match.groups()
    plan=group/"plan.json"
    if plan.exists():
        key=json.loads(plan.read_text()).get("case","")
        match=re.fullmatch(r"boutique/([a-z]+)/([0-9]+)",key)
        if match:
            return match.groups()
    return None


def verify(path,case):
    trace=json.loads(path.read_text())
    folder=REPO/"benchmark/boutique"/case[0]/case[1]
    meta=json.loads((folder/"metadata.json").read_text())
    if meta["namespace"]!=trace["metadata"]["namespace"] or meta["query"] not in trace["question"]:
        return "query_mismatch"
    cache=json.loads((folder/"tool_cache.json").read_text())
    obs={(k.partition(":")[0],v.strip()) for k,v in cache.items() if isinstance(v,str) and len(v.strip())>=100}
    if any((step["action_name"],(step.get("observation") or "").strip()) in obs
           for step in trace["steps"] if step["action_type"]=="tool"):
        return "exact_receipt"
    return "path_query_only"


def score(root, frozen):
    from evaluation import load_ground_truth, prediction_scores
    stats=defaultdict(Counter)
    cases=defaultdict(set)
    by_case=defaultdict(list)
    for r in json.loads(frozen):
        path=root/"data"/r["path"]
        status=r["status"]
        case=locate(path)
        if not case:
            stats["unlinked"][status]+=1
            continue
        check=verify(path,case)
        stats["identity"][check]+=1
        if check=="query_mismatch":
            stats["unlinked"][status]+=1
            continue
        label=load_ground_truth(REPO/"process-label/boutique"/case[0],case[1])
        assert label["root_cause"] and label["fault_object"]
        scores=prediction_scores(r["draft"],label)
        correct=int(scores["JRA"])
        flags=r["verdicts"]
        by_case[case].append((status,correct))
        for key in ("all",status,"family_"+case[0],"vector_"+flags,check+"_"+status):
            c=stats[key]
            c["n"]+=1
            for metric in ("CA","FA","JRA"):
                c[metric]+=int(scores[metric])
            cases[key].add(case)
        if status=="resolved_observable_local":
            stats["accepted_by_cause"][r["top"].partition("@")[0]+"/"+str(correct)]+=1
        elif correct:
            stats["held_correct"][r["validator"]]+=1
        else:
            stats["held_wrong"][r["validator"]]+=1
    for name,group in cases.items():
        stats[name]["cases"]=len(group)
    for items in by_case.values():
        stats["case_repeats"][len(items)]+=1
        stats["patterns"]["mixed_gate"]+=len({s for s,_ in items})>1
        stats["patterns"]["mixed_correctness"]+=len({v for _,v in items})>1
    assert stats["all"]["n"]+sum(stats["unlinked"].values())==107
    print("SCORE",json.dumps({k:v for k,v in stats.items() if not k.startswith(("family_","vector_"))},sort_keys=True))
    for key in sorted(stats):
        if key.startswith(("family_","vector_")):
            print("SLICE",key,json.dumps(stats[key],sort_keys=True))


def main():
    with TemporaryDirectory() as folder,engine(REPO) as rt:
        root=Path(folder)
        frozen=freeze(root,rt)
        print("FROZEN",sha256(frozen).hexdigest(),flush=True)
        restore(root/"data",include=lambda p:p.name=="plan.json")
        score(root,frozen)


if __name__=="__main__":
    main()
