"""Stage 49. Compare the isolated native-only trigger with a post-batch trigger."""
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json

from adapters import REPO, engine
import binding_loop as loop
from binding_probe import wrap, scope_choices, dispatch_binding
from native_cdea_acquisition import observed_identity
from question_routing import histories, restore, locate, signature
from performance_code_scope import ledger_source_scope
from code_semantic_review import effect_context
from cdea_online_state import OnlineLedger
import cdea_bound_source_identity as original


def eligible(agent, fresh, visible=None):
    ledger = agent.ledger
    if not fresh or not ledger.entries:
        return {}
    last = ledger.entries[-1]
    if last["step"] >= 0 or not any(
            (r.get("read") or {}).get("receipt") == last for r in fresh):
        return {}
    if any(r.get("trigger") == "independent_binding_probe" for r in fresh):
        return {}
    identity = observed_identity(last, agent.registry, ledger.namespace)
    if identity is None or any(observed_identity(e, agent.registry, ledger.namespace) == identity
                               for e in ledger.entries[:-1]):
        return {}
    if visible is not None and last["step"] not in visible:
        return {}
    choices = scope_choices(ledger, agent.registry, last)
    return {k:v for k,v in choices.items() if visible is None or v[2] <= visible}


def signals(agent, target):
    l = agent.ledger
    rows = [(c,info) for c,info in l.evaluated if c.identity.partition("@")[2] == "app/"+target]
    flags = Counter()
    for c, info in rows:
        flags["candidates"] += 1
        flags["object_supported"] += l.state["V"][c.identity]["B"] == "supported"
        for axis in "ML":
            flags[axis+"_unknown"] += l.state["V"][c.identity][axis] == "unknown"
            flags[axis+"_no_path"] += (info.get("native_condition_limits",{}).get(axis)
                                       == "no_validated_native_path")
        if "semantic_review_readiness" in info:
            flags["review_"+info["semantic_review_readiness"]["status"]] += 1
        flags["mechanism_indication"] += bool(info.get("mechanism_indication"))
    flags["source_"+ledger_source_scope(l,target)["status"]] += 1
    flags["effect_"+effect_context(l,target)["status"]] += 1
    return flags


def complete(agent, fresh, remaining, events, reverse, stats, visible=None):
    choices = eligible(agent, fresh, visible)
    if not choices:
        return
    last = agent.ledger.entries[-1]
    app = last["args"]["app_name"]
    stats["before"].update(signals(agent, app))
    stats["triggers"][last["tool"]] += 1
    stats["choices"][len(choices)] += 1
    dispatch_binding(agent, remaining, choices, last["step"], events, reverse)
    stats["after"].update(signals(agent, app))


def ordinary_trial(ns, steps, registry, rt, rules, arm, stats):
    events, old = [], []
    ordinary = loop.dispatch.run_ordinary_acquisition
    prior = wrap(ordinary,old)
    first = {}
    revisited = set()
    append = OnlineLedger.append
    def track(ledger, step):
        append(ledger,step)
        last = ledger.entries[-1]
        if arm != "prior" or not last["args"].get("app_name"):
            return
        identity = observed_identity(last,registry,ns)
        if identity is None:
            return
        if identity not in first:
            first[identity] = (last["step"], len(scope_choices(ledger,registry,last)))
    def acquire(agent,history,remaining,decision):
        start = len(agent.records)
        result = prior(agent,history,remaining,decision)
        if decision["mode"] != "ordinary" or not history:
            return result
        ledger = agent.ledger
        last = ledger.entries[-1]
        if arm == "prior":
            if (last["step"] == history[-1].step_id and last["step"] > 0
                    and last["args"].get("app_name") and scope_choices(ledger,registry,last)):
                identity = observed_identity(last,registry,ns)
                origin, choices = first.get(identity,(0,0))
                if origin < 0 and identity not in revisited:
                    revisited.add(identity)
                    stats["repeated"]["earlier_auto"] += 1
                    stats["repeated"]["eligible_at_origin"] += bool(choices)
                    stats["repeated"]["alternatives_at_origin"] += choices
        else:
            complete(agent,agent.records[start:],remaining,events,arm=="reverse",stats)
        return result
    with patch.object(loop.dispatch,"run_ordinary_acquisition",acquire), patch.object(OnlineLedger,"append",track):
        rows, values = loop.dispatch.replay(ns,steps,registry,rt,rules,stats,arm)
    return (events, list(map(signature,rows)), values), bool(revisited)


def panel(stats):
    selected = []
    with TemporaryDirectory() as folder, engine(REPO) as rt:
        from tools.cloudops import build_tool_registry, create_k8s_tools
        root = Path(folder)
        restore(root, include=lambda p:p.name in {"trace.json","model.jsonl","plan.json"})
        rules = rt.component.load_rules()
        cases = set()
        for path, ns, steps in histories(root,Counter(),include_path=True):
            case = locate(path)
            if not case:
                continue
            cases.add(case)
            def run(arm):
                reg = build_tool_registry(create_k8s_tools(
                    str(REPO/"benchmark/boutique"/case[0]/case[1]),system="boutique",fault_category=case[0]))
                return ordinary_trial(ns,steps,reg,rt,rules,arm,stats if arm!="reverse" else defaultdict(Counter))
            base, revisit = run("prior")
            forward, _ = run("forward")
            reverse, _ = run("reverse")
            for name, trial in (("primary",forward),("alternate",reverse)):
                loop.compare(base,trial,stats[name])
            stats["sample"]["traces"] += 1
            stats["sample"]["tie_final_diff"] += forward[2] != reverse[2]
            stats["sample"]["repeat_traces"] += revisit
            stats["sample"]["affected_repeat_traces"] += revisit and bool(forward[0])
            if revisit or forward[0] or reverse[0]:
                journal = [json.loads(s) for s in path.with_name("model.jsonl").read_text().splitlines()]
                selected.append(("boutique/"+"/".join(case),journal,revisit))
        stats["sample"].update(cases=len(cases), selected=len(selected),
                               selected_cases=len({c for c,j,r in selected}))
        assert stats["prior"]["reads"] == 215 and stats["prior"]["prefixes"] == 542
        assert len(cases) == 81 and stats["sample"]["traces"] == 107
    return selected


def code_readiness(agent, target, counts):
    # Separate diagnostic for the existing code review input contract.
    # No change to live candidates, no prompt generation or LLM call.
    from asrs_code_defect import CAUSES, code_conditions
    from code_semantic_review import prepare_packet
    ledger = agent.ledger
    statuses = set()
    packets = set()
    for cause in sorted(CAUSES):
        c, info = code_conditions(ledger, dict(root_cause=cause, fault_object="app/"+target),
                                  observable=True)
        result = prepare_packet(ledger,c,info)
        statuses.add(result["status"])
        if result["packet"]:
            packets.add(result["packet"]["packet_id"])
    counts["shared_packets"] += len(packets)
    counts["mixed_status"] += len(statuses) != 1
    counts.update(statuses)


def native(case,journal,arm,stats):
    # Let the unmodified full harness finish its own identity read first.
    existing = original.complete_visible_source_identity
    additional = None
    def install(ordinary, events, reverse):
        nonlocal additional
        additional = events
        return wrap(ordinary,[])
    def after(agent, **kwargs):
        n = len(agent.ledger.entries)
        if arm not in {"neither","replacement"}:
            l = agent.ledger
            app = l.entries[-1]["args"].get("app_name") if n else None
            if arm == "prior" and app:
                before = signals(agent,app)
                code = Counter()
                code_readiness(agent,app,code)
            existing(agent, **kwargs)
            if arm == "prior" and len(l.entries) > n:
                assert app and len(l.entries) == n+1
                event = agent.records[-1]["visible_source_identity"]
                stats["existing"][event["outcome"]] += 1
                stats["existing"]["trigger_"+l.entries[-2]["tool"]] += 1
                stats["existing"]["read_"+l.entries[-1]["tool"]] += 1
                stats["existing_before"].update(before)
                stats["existing_after"].update(signals(agent,app))
                stats["code_before"].update(code)
                code_readiness(agent,app,stats["code_after"])
        if arm not in {"prior","neither"} and len(agent.ledger.entries) == n:
            complete(agent,kwargs["fresh_records"],kwargs["remaining_models"],additional,
                     arm in {"reverse","replacement"},stats,kwargs["visible_refs"])
    with patch.object(loop,"wrap",install), patch.object(original,"complete_visible_source_identity",after):
        return loop.native(case,journal,arm)


def emit(stats,names):
    for name in names.split():
        print("LOOP",name,json.dumps(stats[name],sort_keys=True),flush=True)


def main():
    stats = defaultdict(Counter)
    selected = panel(stats)
    emit(stats,"sample repeated primary alternate choices triggers before after")
    detail = defaultdict(Counter)
    for case,journal,revisit in selected:
        base, before = native(case,journal,"prior",detail)
        neither, blank = native(case,journal,"neither",defaultdict(Counter))
        replacement, substitute = native(case,journal,"replacement",defaultdict(Counter))
        for label, trial, prompts in (("existing_only",base,before),
                                       ("replacement_only",replacement,substitute)):
            counts = stats[label]
            loop.compare(neither,trial,counts)
            counts["requests"] += len(blank)
            counts["changed_requests"] += sum(x!=y for x,y in zip(blank,prompts,strict=True))
        stats["equivalence"]["same_final"] += base[2] == replacement[2]
        stats["equivalence"]["same_reads"] += base[1] == replacement[1]
        stats["equivalence"]["same_prompt_sequence"] += before == substitute
        for arm in ("forward","reverse"):
            trial, after = native(case,journal,arm,detail if arm=="forward" else defaultdict(Counter))
            counts = stats["native_"+arm]
            loop.compare(base,trial,counts)
            counts["repeat_traces_changed"] += revisit and trial[2]!=base[2]
            counts["requests"] += len(before)
            counts["changed_requests"] += sum(x!=y for x,y in zip(before,after,strict=True))
            counts["prompt_before"] += sum(len(p.encode()) for p in before)
            counts["prompt_after"] += sum(len(p.encode()) for p in after)
    emit(stats,"native_forward native_reverse existing_only replacement_only equivalence")
    for name, counts in detail.items():
        print("LOOP","native_"+name,json.dumps(counts,sort_keys=True))


if __name__ == "__main__":
    main()
