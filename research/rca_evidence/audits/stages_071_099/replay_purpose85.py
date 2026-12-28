"""Fixed native requests, then isolated scripted branches. No live SDK, no scoring."""
from collections import Counter
from contextlib import nullcontext
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

from asrs_quota_context import inventory
from candidate_replay82 import first_submit, signature
from cdea_actions import validated_arguments
import cdea_gap_guidance as g
from cdea_node_probe import node_history
from cdea_quiet_placement import PlacementLedger
from diagnostic_isolation_probe import metadata_canary
from gap_guidance80 import run
from object_trajectory import stage, read, engine, need, REPO
from purpose85 import evidence, proposal, repeated, target
from shared_output_protocol import REMINDER


def native(case, replies, directory, *, remove=False):
    saved = g.advance
    cuts = []
    def inject(acq, history):
        block = saved(acq,history)
        if history and repeated(acq.ledger.entries,acq.records):
            cuts.append(len(history))
            if remove:
                acq.records[-1].update(reason="unchanged",packet=None)
                return ""
        return block
    with patch.object(g,"advance",inject):
        trace,advice = run(case,replies,directory)
    return trace["steps"],advice,cuts


def checked_native(case, archived, directory):
    replies = [s["raw_model_output"] for s in archived]
    steps,advice,cuts = native(case,replies,directory/"original")
    if cuts:
        other,filtered,again = native(case,replies,directory/"filtered",remove=True)
        need(cuts==again,"Duplicate detection drift")
        for i,(old,new) in enumerate(zip(steps,other,strict=True)):
            message = old["prompt"]
            if i in cuts:
                block = g.render(advice[i-1]["packet"])
                need(block and message.endswith(block+REMINDER) and not filtered[i-1]["packet"],"Missing block")
                message = message[:-len(block+REMINDER)]+REMINDER
            need(message==new["prompt"] and signature(old)==signature(new)
                 and old["raw_model_output"]==new["raw_model_output"],"Non-local edit")
    return steps,advice,cuts


def branch(rt,registry,ns,steps,frontier,mode):
    from runtime.core import ToolExecutor
    ex = ToolExecutor(registry)
    ledger = PlacementLedger(ns,rt.component,rt.component.load_rules())
    for step in steps:
        if step["action_type"]=="tool":
            ledger.append(NS(**step))
    rows,reason = g.frontier(ledger,registry)
    need(reason=="offer" and rows==frontier,"Different initial evidence")
    actions, outcomes = [], Counter()
    pairs = set()
    empty = set()
    seen = set()
    def observe(wire,kind):
        tool,args = wire["tool"],wire["arguments"]
        canonical = validated_arguments(tool,args,registry,ns)
        need(canonical is not None and wire["basis"] in {e["step"] for e in ledger.entries
             if e["status"]=="observed" and not e.get("error")}, "Unbound action")
        key = g.identity(tool,canonical)
        need(key not in seen,"Loop")
        seen.add(key)
        raw = ex.execute(tool,args)
        ref = len(steps)+len(actions)+1
        ledger.append(NS(step_id=ref,action_type="tool",action_name=tool,action_input=args,
                         observation=raw["observation"],error=raw["error"]))
        effect = ledger.actions[-1]["effect"]
        outcomes["verdict_delta"] += int(bool(ledger.actions[-1]["delta"]["changes"]))
        outcomes["receipt_bytes"] += len(raw["observation"].encode())
        actions.append(kind)
        outcomes["tracked_change"] += int(bool(effect["attributed"]))
        outcomes["no_tracked_effect"] += int(effect["outcome"]=="no_tracked_diagnostic_effect")
        if kind=="owner_binding":
            outcomes["bound_owner"] += int(any(x["condition"]=="B" and x["after"]=="supported"
                                                 for x in effect["attributed"]))
        if kind=="node":
            local = node_history(raw["observation"],args["name"])
            outcomes["ordered_node"] += int(local["status"] in ("toward_enabled","toward_disabled"))
        if kind=="quota":
            outcomes["quota_fields"] += int(bool(inventory(raw["observation"])))
        return ledger.entries[-1]["status"]=="observed"

    while reason=="offer":
        row = rows[0]
        goal, = row["goals"]
        check = row["check"]
        if goal=="service_impact":
            workload = target(ledger,check)
            need(workload,"Missing deployment")
            name,labels = workload
            before = evidence(ledger,labels)
            selected = proposal(ledger,registry,check,mode)
            if mode=="coverage" and before["tables"] and before["unresolved"]:
                # Reuse a named empty table if the selector view covers all displayed matches.
                pre = proposal(ledger,registry,check,mode,after_list=True)
                if pre and observe(pre,"selectors"):
                    now = evidence(ledger,labels)
                    if now["paired"] and now["eligible"]==now["paired"] and not now["unresolved"]:
                        selected = None
                        outcomes["reuse_table"] += 1
            if selected is None:
                outcomes["reuse_service_detail"] += int(mode=="named")
            elif selected==check:
                observe(selected,"endpoints")
            elif mode=="reuse":
                observe(selected,"selectors")
                current = evidence(ledger,labels)
                if not current["paired"] or current["eligible"]!=current["paired"] or current["unresolved"]:
                    outcomes["fallback"] += 1
                    observe(check,"endpoints")
                else:
                    outcomes["reuse_table"] += 1
            else:
                ok = observe(selected,"service_detail")
                facts = evidence(ledger,labels)
                if not ok or name not in facts["eligible"] & (facts["empty"] | facts["blank"]):
                    outcomes["fallback"] += 1
                    observe(check,"endpoints")
            if mode=="coverage" and selected==check and (extra:=proposal(ledger,registry,check,mode,after_list=True)):
                observe(extra,"selectors")
            after = evidence(ledger,labels)
            pairs = after["paired"]
            empty = after["empty"]
            outcomes.update(service_windows=1,prior_explicit=int(bool(before["empty"])),
                            explicit=int(bool(after["empty"])),template_and_explicit=int(bool(after["paired"])),
                            template_and_blank=int(bool(after["blank"] & after["eligible"])),
                            template_and_either=int(bool((after["empty"] | after["blank"]) & after["eligible"])),
                            new_explicit_pairs=len(after["paired"]-before["paired"]),
                            multiple_pairs=int(len(after["paired"])>1),
                            different_name_pairs=len(after["paired"]-{name}))
            # Service alternatives are single-purpose. Audit what the old policy still offers.
            nxt,end = g.frontier(ledger,registry)
            if end=="offer":
                need(mode!="baseline" and nxt[0]["goals"]==["service_impact"], "Unrelated goal dropped")
                outcomes["list_deferred"] += 1
            else:
                need(end=="no_admissible_check","Unexpected service exit")
            break
        kind = {"nodes":"node","resourcequota":"quota","replicaset":"owner_binding"}[check["arguments"]["resource_type"]]
        need(observe(check,kind),"Missing common read")
        rows,reason = g.frontier(ledger,registry)
    need(reason in ("no_admissible_check","offer"), "Unexpected exit")
    return actions,outcomes,pairs,empty


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    modes = ("baseline","named","coverage","reuse")
    tally,events,unique = Counter(),Counter(),set()
    data = {m:Counter() for m in modes}
    lengths = {m:Counter() for m in modes}
    scoped = {m:Counter() for m in modes}
    cases = {m:{} for m in modes}
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        _,records = stage(root)
        need(len(records)==139 and len({r[1] for r in records})==96,"Different panel")
        with engine(REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            from runtime.core import OutputParser
            from tools.cloudops import create_k8s_tools,build_tool_registry
            parsed = [first_submit(rec,OutputParser()) for rec in records]
            need(len(set(rid for _,rid in parsed))==len(records),"Duplicate draft")
            for i,((path,case,n,_,_,_),_) in enumerate(parsed):
                trace = read(path)
                saved = trace["steps"][:n]
                key = "boutique/"+"/".join(case)
                steps,advice,cuts = checked_native(key,saved,root/str(i))
                aligned = all(signature(a)==signature(b) for a,b in zip(saved[:-1],steps[:-1],strict=True))
                need(steps[-1]["action_type"]=="submit" and not steps[-1]["error"],"No first draft")
                events.update(r["reason"] for r in advice)
                offers = [r for r in advice if r["reason"]=="offer"]
                tally.update(traces=1,aligned=int(aligned),requests=len(steps),offers=len(offers),
                             tool_steps=sum(s["action_type"]=="tool" for s in steps),
                             traces_with_offer=int(bool(offers)), duplicate_notices=len(cuts),
                             removed_bytes=sum(len(g.render(advice[j-1]["packet"]).encode()) for j in cuts))
                if not offers:
                    continue
                unique.add(case)
                tally["aligned_offer_traces"] += int(aligned)
                unique_offers = [r for r in offers if r["request"]-1 not in cuts]
                need(len(unique_offers)==1,"Unexpected multiple distinct branches")
                start, = unique_offers
                prefix = steps[:start["request"]-1]
                location = REPO/"benchmark"/key
                with metadata_canary(location) as audit:
                    reg = build_tool_registry(create_k8s_tools(str(location),system="boutique",fault_category=case[0]))
                    results = {m:branch(rt,reg,trace["metadata"]["namespace"],prefix,start["frontier"],m)
                               for m in modes}
                need(not audit["label_read_attempts"],"Label access")
                baseline = results["baseline"][0]
                for m,(actions,stats,pairs,empty) in results.items():
                    data[m].update(empty_rows_lost=len(results["baseline"][3]-empty),
                                   explicit_pairs_lost=len(results["baseline"][2]-pairs),
                                   explicit_pairs_added=len(pairs-results["baseline"][2]))
                    data[m].update(stats)
                    data[m].update(actions)
                    data[m].update(scripted_reads=len(actions),same_path=int(actions==baseline),
                                   earlier=int(len(actions)<len(baseline)),later=int(len(actions)>len(baseline)))
                    lengths[m][str(len(actions))] += 1
                    if stats["service_windows"]:
                        cases[m].setdefault(case,[]).append(stats)

    for m in modes:
        for rows in cases[m].values():
            scoped[m]["cases"] += 1
            for field in ("template_and_explicit","template_and_either","multiple_pairs"):
                scoped[m][field+"_all_repeats"] += int(all(row[field] for row in rows))
                scoped[m][field+"_any_repeat"] += int(any(row[field] for row in rows))
    tally["offer_cases"] = len(unique)
    tally["filtered_offers"] = tally["offers"]-tally["duplicate_notices"]
    return dict(fixed_native=tally, requests_after_first=events, scripted=data,
                reads_before_handoff=lengths, service_cases=scoped, paid_requests=0)


if __name__=="__main__":
    from contextlib import redirect_stdout
    from io import StringIO
    with redirect_stdout(StringIO()):
        result = main()
    print(json.dumps(result,sort_keys=True,indent=2))
