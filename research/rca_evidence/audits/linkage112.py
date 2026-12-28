"""CDEA-03.4: terminal evidence audit on a fixed tool history, no Submit hook."""
from collections import Counter, defaultdict
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import block_models88  # noqa: F401
import tiktoken
import ranking111 as rank
import discrimination110 as prev
from inheritance109 import REPO, BASE, fixture, stage, engine, need, sha, encode
from asrs_scheduling import check, CORDON
from cdea_actions import select_check, condition_targets
from cdea_candidate_sets import usable_refs
from cdea_node_probe import node_history
from cdea_supplement import canonical
from observation_helpers import response_status
from causal112 import isolated_node, geometry, active_owner, event_signals, sourced_followups


def restore(s, rt, rules):
    ledger = prev.PlacementLedger(s.ns, rt.component, rules)
    for r in s.arms["direct"].obs:
        ledger.append(NS(prompt="", **prev.step(r)))
    need(prev.evidence(ledger)==s.terminal["view"], "Terminal ledger changed")
    return ledger


def inventory(ledger, reg):
    """Only receipt-bound, scoped candidates. A shared wire keeps all its targets."""
    valid = usable_refs(ledger)
    ns = ledger.namespace
    before = {canonical(e["tool"],e["args"],reg,ns):e for e in ledger.entries}
    views = prev.local(prev.evidence(ledger))
    candidates = {}
    plans = {}
    wires = []
    skipped = Counter()
    for c, info in ledger.evaluated:
        scope = tuple(info.get("competition_scope_key") or ())
        target = scope,c.identity
        r = views.get(target)
        if not r or not prev.has(r,"B") or info.get("candidate_source")!="observed":
            continue
        def offer(w, kind):
            act = canonical(w["tool"],w["arguments"],reg,ns)
            if not act or w["basis"] not in valid:
                skipped["invalid"] += 1
                return
            if act in before:
                skipped["attempted"] += 1
                if before[act]["step"] in valid and kind in ("node","events"):
                    entry["reuse"].append((kind,before[act]["step"]))
                return
            if not select_check([w],ledger,reg)[0]:
                skipped["not_admitted"] += 1
                return
            if kind=="follow":
                wires.append((target,act,w["basis"]))
                return
            plan = plans.setdefault(act,dict(action=act,targets=[]))
            plan["targets"].append(dict(target=target,kind=kind,basis=w["basis"],
                                         yes=w["supports"],no=w["challenges"]))
        mechanism = r["proof"]["M"]["verdict"]=="unknown"
        link = prev.has(r,"BM") and r["proof"]["L"]["verdict"]=="unknown"
        entry = dict(pod=info.get("pod"),rs=info.get("replicaset"),reuse=[],
                     missing_M=mechanism,missing_L=link,shape=None)
        candidates[target] = entry
        for w in info.get("next_checks") or ():
            offer(w,"follow")
            if mechanism and not condition_targets(info):
                offer(w,"prerequisite")
        if not link or info.get("validator")!="snapshot_scheduling":
            continue
        capture = info.get("captured_placement_predicates") or {}
        domain = info.get("placement_domain") or {}
        refs = set(capture.get("refs",()))
        if (not refs or not refs <= valid or not info.get("pod")
                or sorted(capture["nodes"]) != sorted(domain.get("nodes",()))):
            continue
        name = c.identity.partition("@")[0]
        entry["shape"] = geometry(capture["nodes"],capture["blocked"],name,
                                  domain["remaining_nodes"],info.get("link_limit")=="residual_coverage_only")
        # No time comparison across unsynchronized captures. Only request the
        # namespace event inventory and histories of observed cordoned nodes.
        pods = [i for i,v in ledger.facts("pod") if i in refs and v["name"]==info["pod"]]
        clusters = [e["step"] for e in ledger.entries if e["step"] in refs
                    and e["tool"]=="GetClusterConfiguration"]
        if len(pods)==1:
            offer(check("GetResources",dict(namespace=ns,resource_type="events"),pods[0],
                        "Namespace events identify a change tied to the same Pending Pod.",
                        "No comparable event or timestamp for the bound Pod."),"events")
        if len(clusters)==1:
            for node in sorted(capture["blocked"].get(CORDON,())):
                offer(check("DescribeResource",dict(resource_type="nodes",name=node),clusters[0],
                            "Same-node history shows a transition toward unschedulable.",
                            "Reverse transition or no verifiable event order."),"node")
    return dict(plans=sorted(plans.values(),key=encode),candidates=sorted(candidates.items(),key=encode),
                wires=sorted(wires,key=encode),skipped=skipped)


def read_signals(kind, args, text, facts, ns):
    if kind=="node":
        return {"node_"+node_history(text,args["name"])["status"]:True}
    if kind=="events":
        return event_signals(text,facts["pod"])
    if args.get("resource_type")=="deployments":
        return dict(active_owner=active_owner(text,ns,args["name"],facts["rs"]))
    return {}


def plan(s, rt, rules):
    ledger = restore(s,rt,rules)
    data = inventory(ledger, prev.registry(s.case))
    for _,entry in data["candidates"]:
        seen = []
        for kind,i in entry["reuse"]:
            wire = next(e for e in ledger.entries if e["step"]==i)
            seen.append(read_signals(kind,wire["args"],ledger.raw(i),entry,s.ns))
        entry["existing"] = seen
    return data


def fork(s, one, rt, rules, tok):
    """Each probe starts over, with the exact 107 sequence as the removal control."""
    ledger = restore(s,rt,rules)
    reg = prev.registry(s.case)
    action = one["action"]
    need(one in inventory(ledger,reg)["plans"],"Frozen admission drift")
    ref = max([abs(e["step"]) for e in ledger.entries]+[0])+1
    extra = prev.run(action,reg,ref)
    raw = extra["observation"] or ""
    state = response_status(raw)
    if extra["error"] and state=="observed":
        state = "scope_or_tool_error"
    ledger.append(NS(prompt="",**extra))
    new = inventory(ledger,reg)
    view = prev.evidence(ledger)
    goals = []
    candidates = dict(s.plan["candidates"])
    for t in one["targets"]:
        target, kind = t["target"],t["kind"]
        signals = {}
        if state=="observed":
            signals = read_signals(kind,extra["action_input"],raw,candidates[target],s.ns)
        follow = sourced_followups(s.plan["wires"],new["wires"],target,ref)
        row = prev.local(view).get(target)
        def proved(axis):
            if not row:
                return False
            f = row["proof"][axis]
            return f["verdict"]=="supported" and ref in f["positive"]
        goals.append(dict(target=target,kind=kind,signals=signals,
                          unlock=sorted({a[0] for a in follow}),M=proved("M"),L=proved("L")))
    return dict(extra=extra,view=view,goals=goals,state=state,raw_tokens=len(tok.encode_ordinary(raw)))


def grade(s, history):
    from evaluation import (load_ground_truth, load_process_annotation, prediction_scores,
                            agent_trajectory, evaluate_trajectory)
    folder = REPO/"process-label/boutique"/s.case[0]
    label = load_ground_truth(folder,s.case[1])
    ann = load_process_annotation(folder,s.case[1])
    def correct(name):
        cause,sep,obj = name.partition("@")
        return bool(sep and prediction_scores([dict(root_cause=cause,fault_object=obj)],label)["JRA"])
    def auto(seq):
        ev = evaluate_trajectory(ann,agent_trajectory(dict(steps=[
            dict(r,step_id=i) for i,r in enumerate(seq,1)])))
        return set(ev.established_ids)-set(ev.manual_review_milestones)
    old = s.terminal["view"]
    seq = [prev.step(r) for r in s.arms["direct"].obs]
    base = auto(seq)
    details = dict(s.plan["candidates"])
    gap = history["gap"]
    axis = gap["axis"] if gap else ""
    targets = {key for key,f in details.items() if axis and correct(key[1]) and f["missing_"+axis]}
    need(not axis or targets,"Unmatched terminal target")
    summary = Counter()
    for k in targets:
        f = details[k]
        shape = f["shape"]
        if shape:
            summary.update({flag:int(bool(shape[flag])) for flag in
                ("alone","joint_only","overlap","multiple","residual","scope_flag","scope_only","own_relax")})
            summary["shapes"] += 1
        for existing in f["existing"]:
            summary.update({"reuse_"+k:int(v) for k,v in existing.items()})
    outputs = []
    # Secondary descriptive audit. Never feed this grouping to the selector.
    # Reconstruct the node-only subset from evidence frozen before any outcomes.
    restricted = []
    temporal = Counter()
    for t in s.probes:
        if not any(g["kind"]=="node" for g in t["goals"]):
            continue
        args = t["extra"]["action_input"]
        disabled = any(g["signals"].get("node_toward_disabled") for g in t["goals"])
        scope_keys = {g["target"][0] for g in t["goals"] if g["kind"]=="node"}
        same = [(key,blocks) for key,blocks in s.filters if key[0] in scope_keys
                and key[1].partition("@")[0]==CORDON and args["name"] in blocks.get(CORDON,())]
        eligible = bool(same) and all(isolated_node(blocks,CORDON,args["name"]) for _,blocks in same)
        if eligible:
            restricted.append(disabled)
        temporal.update(node_reads=1,order=int(disabled),
                        observed_cordon=int(bool(same)),
                        observed_match=int(disabled and any(correct(key[1]) for key,_ in same)),
                        observed_other=int(disabled and any(not correct(key[1]) for key,_ in same)),
                        isolated=int(eligible),isolated_order=int(eligible and disabled))
    if len(restricted)==1:
        temporal.update(unique=1,unique_order=int(restricted[0]))
    elif len(restricted)>1:
        temporal["tie"]=1
    for trial in s.probes:
        e = trial["extra"]
        effects = prev.effects(old,trial["view"],e["step_id"],correct)
        after = auto(seq+[e])
        matched = [t for t in trial["goals"] if t["target"] in targets]
        tag = e["action_name"]+"_"+str(e["action_input"].get("resource_type",""))
        stats = dict(effects,auto_plus=len(after-base),auto_minus=len(base-after),
                     failed=trial["state"]!="observed", matched=bool(matched),
                     unlock=any(t["unlock"] for t in trial["goals"]))
        if matched and tag=="DescribeResource_deployments":
            # Verify a real active revision and a previously read manifest
            # jointly cited by the same candidate's mechanism validator.
            yaml_refs = {r["step"] for r in s.arms["direct"].obs
                         if r["tool"]=="GetAppYAML" and r["status"]=="observed"
                         and r["arguments"].get("app_name")==e["action_input"]["name"]}
            if yaml_refs:
                summary["prior_yaml"]=1
            for t in matched:
                result = prev.local(trial["view"]).get(t["target"])
                if t["M"] and result and yaml_refs.intersection(result["proof"]["M"]["positive"]):
                    summary["joint_citation"]=1
        outputs.append(dict(source=tag,status=trial["state"],tokens=trial["raw_tokens"],
                            stats=stats,follow=sorted({a for t in trial["goals"] for a in t["unlock"]})))
        for kind in {t["kind"] for t in matched}:
            sub = [t for t in matched if t["kind"]==kind]
            flags = {k for t in sub for k,v in t["signals"].items() if v}
            summary.update([kind+"_probe",kind+"_"+trial["state"],*flags])
            summary.update({"unlocks_"+a for t in sub for a in t["unlock"]})
            if any(t[axis] for t in sub):
                summary["cited_target"] += 1
    return dict(trace=s.trace,axis=axis,draft=history["draft"],summary=summary,temporal=temporal,probes=outputs)


def report(strict, prior, plans, receipts):
    history = {r["trace"]:r for r in prior["rows"]}
    rows = [grade(s,history[s.trace]) for s in strict]
    groups, sources = {}, defaultdict(Counter)
    for axis in ("all","M","L"):
        for wrong in (False,True):
            group = [(s,r) for s,r in zip(strict,rows,strict=True)
                     if (axis=="all" or r["axis"]==axis) and (not wrong or not r["draft"])]
            totals = Counter(traces=len(group),cases=len({tuple(s.case) for s,r in group}))
            totals.update(order_cases=len({tuple(s.case) for s,r in group if r["temporal"]["order"]}))
            for s,r in group:
                totals.update({"time_"+k:1 for k,v in r["temporal"].items() if v})
                trials = r["probes"]
                totals.update(probed=int(bool(trials)),reads=len(trials))
                totals.update({k:1 for k,v in r["summary"].items() if v})
                totals.update({"any_"+k:1 for k in {k for t in trials for k,v in t["stats"].items() if v}})
                if axis=="all" and not wrong:
                    for t in trials:
                        a = sources[t["source"]]
                        a.update(reads=1,raw_tokens=t["tokens"])
                        a[t["status"]] += 1
                        a.update(t["stats"])
                        a.update({"unlocks_"+k for k in t["follow"]})
            groups[axis+("_wrong" if wrong else "")] = totals
    return dict(plans=plans,receipts=receipts,groups=groups,sources=sources,rows=rows)


def main():
    tok = tiktoken.get_encoding("cl100k_base")
    refs = fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"]
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        root = Path(tmp)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            data = [rank.collect(rec,ref,root/str(ref["trace"]),tok,rt)
                    for rec,ref in zip(records,refs,strict=True)]
            strict = [s for s,_ in data if s.strict]
            rules = rt.component.load_rules()
            for s in strict:
                s.terminal = rank.terminal(s,rt,rules)
                s.plan = plan(s,rt,rules)
                s.filters = sorted([((tuple(info["competition_scope_key"]),c.identity),
                                     info["captured_placement_predicates"]["blocked"])
                                    for c,info in restore(s,rt,rules).evaluated
                                    if info.get("candidate_source")=="observed"
                                    and info.get("competition_scope_key")
                                    and info.get("captured_placement_predicates")],key=encode)
            def freeze():
                return sha(encode([(s.trace,s.plan) for s in strict]))
            plans = freeze()
            for s in strict:
                with fixture.metadata_canary(REPO/"benchmark/boutique"/s.case[0]/s.case[1]) as guard:
                    s.probes = [fork(s,p,rt,rules,tok) for p in s.plan["plans"]]
                need(not guard["label_read_attempts"],"Unexpected evaluation access")
            need(freeze()==plans,"Plan drift")
            receipts = sha(encode([(s.trace,s.probes) for s in strict]))
        need(plans=="4e098ac804e64685c1a7c8aac1801182bdc6b04ed1c50bc91cbad47f96be4ff9"
             and receipts=="9aa02e4603a5588e3cb1921ffc638a557ad8bdf2aa03b3adbce3d6adad4997c4",
             "Secondary audit changed the frozen probes")
        seal = sha(encode([(s.trace,s.ranks,s.terminal) for s in strict]))
        prior = rank.report(strict,fixture.read(BASE/"experiments/results/DISCRIMINATION110.json"),seal)
        need(encode(prior)==encode(fixture.read(BASE/"experiments/results/RANKING111.json")), "Frozen 111 changed")
        results = report(strict,prior,plans,receipts)
    print(encode(results))


if __name__=="__main__":
    main()
