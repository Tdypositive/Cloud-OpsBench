"""Counterbalanced event and candidate controls for exposed development histories only."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from asrs_scheduling import CORDON
from candidate_context82 import project, render
from candidate_replay82 import first_submit, reverse_order
from cdea_gap_guidance import frontier
from cdea_quiet_placement import PlacementLedger, owner_read
from cdea_node_probe import node_history
from diagnostic_isolation_probe import metadata_canary
from object_trajectory import stage, engine, REPO, read, need
from placement_timing83 import anchor, assess, order, alternate_histories


def variations(bound):
    """Detached, synthetic node readings for a fixed premise. Never alter a benchmark file."""
    node = bound["node"]
    def event(yes, no, state="true", name=node):
        def line(age, kind):
            return f" Normal {kind} {age} kubelet Node {name} status is now: {kind}\n" if age else ""
        return (f"Name: {name}\nUnschedulable: {state}\nEvents:\n" +
                line(yes, "NodeSchedulable") + line(no, "NodeNotSchedulable"))
    other = bound["others"][0]
    return {
        "earlier": event("9m","3m"),
        "later": event("9m","5s"),
        "reverse": event("5s","3m","false"),
        "missing": event(None,None),
        "single": event(None,"3m"),
        "overlap": event("3m","3m"),
        "conflict": event("5s","3m"),
        "wrong_identity": event("9m","3m",name=other),
    }


def compare_orders(view, bound, tool, args, raw):
    result = assess(bound, tool, args, raw)
    packet = dict(view, timing=result)
    rev = reverse_order(packet)
    need(rev != packet and reverse_order(rev) == packet and
         json.loads(render(rev).splitlines()[-1]) == rev, "Unbalanced candidate render")
    # Rebuild the observation independently for the other presentation.
    other = assess(bound, tool, args, raw)
    need(other == result and rev["timing"] == other and rev["refs"] == packet["refs"],
         "Presentation changed observation")
    return result


def branch(rec, rt, rules):
    from runtime.core import ToolExecutor
    from tools.cloudops import create_k8s_tools, build_tool_registry
    path, case, n, draft, _, _ = rec
    trace = read(path)
    root = REPO/"benchmark/boutique"/case[0]/case[1]
    reg = build_tool_registry(create_k8s_tools(str(root),system="boutique",fault_category=case[0]))
    executor = ToolExecutor(reg)
    ledger = PlacementLedger(trace["metadata"]["namespace"],rt.component,rules)
    for s in trace["steps"][:n-1]:
        if s["action_type"] == "tool":
            ledger.append(NS(**s))
    rows, reason = frontier(ledger,reg)
    if reason != "reuse" and not (reason == "offer" and rows[0]["goals"] == ["owner_binding"]):
        return None
    # Explicit negative controls: probe the same suppressed path on reuse prefixes only.
    check = owner_read(ledger,reg)
    need(check is not None, "Missing ownership check")
    if reason == "offer":
        need(check["arguments"] == rows[0]["check"]["arguments"], "Different owner")
    def observe(tool, args):
        response = executor.execute(tool, args)
        need(response["success"] and not response["error"], "Snapshot unavailable")
        return response["observation"]

    def append(i, tool, args, raw):
        ledger.append(NS(step_id=i, action_name=tool, action_input=args,
                         action_type="tool", observation=raw, error=None))
    t,a=check["tool"],check["arguments"]
    append(n,t,a,observe(t,a))
    view = project(ledger)
    bound = anchor(ledger,view)
    need(bound and len(view["candidates"]) == 2, "No unique comparison")
    pair = [item["mechanism"] for item in view["candidates"]]
    evidence = next(info["captured_placement_predicates"] for c,info in ledger.evaluated
                    if c.identity == CORDON+"@"+bound["target"])
    worlds = alternate_histories(evidence["nodes"],evidence["blocked"],pair,bound["node"])
    need(worlds == alternate_histories(evidence["nodes"],evidence["blocked"],pair[::-1],bound["node"]),
         "Order-dependent set comparison")
    next_rows, decision = frontier(ledger,reg)
    need(decision == "offer", "Missing follow-up")
    wire = next_rows[0]["check"]
    tool,args=wire["tool"],wire["arguments"]
    need(args["name"] == bound["node"], "Different target")
    original=observe(tool,args)
    actual=compare_orders(view,bound,tool,args,original)
    other_events=Counter()
    for other in bound["others"]:
        params = dict(args,name=other)
        data = observe(tool,params)
        other_events[node_history(data,other)["status"]] += 1
        need(assess(bound,tool,params,data)["status"] == "out_of_scope", "Foreign node accepted")
    controls={}
    for variant,body in variations(bound).items():
        outcome = compare_orders(view,bound,tool,args,body)
        controls[variant] = (outcome["status"], outcome["local_direction"],
                             order(outcome["lead_range_if_aligned"],0))
    append(n+1, tool, args, original)
    end = project(ledger)
    need(end and end["candidates"] == view["candidates"] and end["history"]["observed_node"] == bound["node"],
         "Candidate or target drift")
    facts = [(c.identity, tuple(c.conditions[k].value for k in "BMLX"))
             for c, info in ledger.evaluated if info.get("candidate_source")=="observed"]
    return dict(case=case, cohort=reason, original=actual, controls=controls,
                others=other_events, pairs=view["candidates"], draft=draft,
                flags=dict(facts), worlds=worlds, failure=bound["failure"])


def held_out(rows):
    """Diagnostic only. Exclude all repeats of the tested case. Use no event or identifier features."""
    counts = Counter()
    for row in rows:
        training = {}
        for x in rows:
            if x["case"] == row["case"] or x["mechanisms"] != row["mechanisms"]:
                continue
            need(training.setdefault(x["case"],x["truth"]) == x["truth"], "Inconsistent label")
        votes = Counter(training.values()).most_common()
        if not votes or (len(votes)>1 and votes[0][1] == votes[1][1]):
            counts["unknown"] += 1
        else:
            predicted = votes[0][0]
            counts["covered"] += 1
            counts["correct"] += int(predicted == row["truth"])
    return dict(counts)


def summarize(rows):
    from evaluation import load_ground_truth, prediction_scores
    groups = defaultdict(list)
    for row in rows:
        cat,name = row["case"]
        label = load_ground_truth(REPO/"process-label/boutique"/cat,name)
        row["mechanisms"] = tuple(sorted(c["mechanism"] for c in row["pairs"]))
        row["truth"] = label["root_cause"]
        row["hits"] = [bool(prediction_scores([dict(root_cause=c["mechanism"],fault_object=c["target"])],label)["JRA"])
                       for c in row["pairs"]]
        row["lead"] = bool(prediction_scores(row["draft"], label)["JRA"])
        groups[row["cohort"]].append(row)
    summary = {}
    for group,items in sorted(groups.items()):
        clocks = {}
        for skew in (0,5,10,15,20,None):
            clocks[str(skew) if skew is not None else "unbounded"] = dict(Counter(
                order(r["original"]["lead_range_if_aligned"],skew) for r in items))
        others = sum((r["others"] for r in items),Counter())
        intervals = {r["case"]:r["original"]["lead_range_if_aligned"] for r in items}
        features = Counter("+".join(r["mechanisms"]) for r in items)
        summary[group] = dict(traces=len(items), cases=len(intervals), mechanisms=dict(features),
            first_correct=sum(r["hits"][0] for r in items), reverse_first_correct=sum(r["hits"][1] for r in items),
            lead_correct=sum(r["lead"] for r in items), true_mechanisms=dict(Counter(r["truth"] for r in items)),
            correct_in_pair=sum(any(r["hits"]) for r in items), direction=dict(Counter(r["original"]["status"] for r in items)),
            alternate_histories=sum(bool(r["worlds"]) for r in items),
            synthetic_last_loss={k:dict(Counter(r["worlds"][k] for r in items if r["worlds"]))
                                 for k in ("if_rival_earlier","if_rival_later")},
            clocks=clocks, distinct_case_intervals=sorted(v for v in intervals.values() if v),
            other_nodes=dict(others), traces_with_other_enabled=sum(r["others"]["toward_enabled"]>0 for r in items),
            paired_link_supported=sum(any(r["flags"][c["mechanism"]+"@"+c["target"]][2]=="supported"
                                          for c in r["pairs"]) for r in items))
    controls = {}
    for v in rows[0]["controls"]:
        controls[v] = dict(Counter("/".join(x or "-" for x in r["controls"][v]) for r in rows))
    unique = {r["case"]:r for r in rows}
    need(all((r["mechanisms"],r["truth"],r["original"]) ==
             (unique[r["case"]]["mechanisms"],unique[r["case"]]["truth"],unique[r["case"]]["original"])
             for r in rows), "Case-level pooling is not justified")
    return dict(histories=139, distinct_histories_cases=96, groups=summary, synthetic=controls,
                synthetic_ordered_presentations=2*len(rows)*len(controls), observed_presentations=2*len(rows),
                mechanism_set_only_by_trace=held_out(rows),mechanism_set_only_by_case=held_out(list(unique.values())),
                paid_calls=0)


def main():
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        _,records = stage(Path(d))
        need(len(records)==139 and len({r[1] for r in records})==96, "Panel changed")
        with engine(REPO) as rt:
            from runtime.core import OutputParser
            corrected=[first_submit(r,OutputParser()) for r in records]
            need(len({rid for _,rid in corrected})==len(records),"Duplicate draft")
            rules=rt.component.load_rules()
            rows=[]
            for rec,_ in corrected:
                with metadata_canary(REPO/"benchmark/boutique"/rec[1][0]/rec[1][1]) as report:
                    row=branch(rec, rt, rules)
                need(not report["label_read_attempts"],"Premature scoring")
                if row:
                    rows.append(row)
            need(Counter(r["cohort"] for r in rows)=={"offer":13,"reuse":7}, "Group drift")
            result=summarize(rows)
    print(json.dumps(result,indent=2,sort_keys=True))


if __name__=="__main__":
    main()
