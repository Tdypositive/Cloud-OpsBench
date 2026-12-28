"""Probe native snapshot tools on the phase 83 development panel. No model or scoring."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from asrs_scheduling import CORDON
from candidate_context82 import project
from candidate_replay82 import first_submit
from cdea_gap_guidance import frontier
from cdea_node_probe import node_history
from cdea_quiet_placement import PlacementLedger, owner_read
from diagnostic_isolation_probe import metadata_canary
from object_trajectory import stage, engine, REPO, read, need
from observation_helpers import field, named, response_status
from placement_timing83 import anchor, order
from placement_window84 import created, gap, pod_age, closing_change


def controls(domain, pair):
    """Use a different oracle from the interval rule: prescribe one final blocker."""
    nodes, blocked = domain["nodes"], domain["blocked"]
    def change(k, when):
        affected = set(blocked[k]) - set().union(*(set(v) for j,v in blocked.items() if j != k))
        return (k, sorted(affected), when)
    counts = Counter()
    for last in pair:
        first, = set(pair)-{last}
        early = change(first, [2,3])
        late = change(last, [5,6])
        variants = {
            "ordered": ([early,late], True, "strict_last_loss", last),
            "already_blocked": ([change(first,[-6,-5]),change(last,[-3,-2])], True, "blocked_at_entry", None),
            "missing": ([late], True, "unknown", None),
            "overlap": ([early,change(last,[3,4])], True, "unknown", None),
            "unverified_clock": ([early,late], False, "unknown", None),
            "conflict": ([early,late,change(last,[7,8])], True, "conflict", None),
            "wrong_nodes": ([early,(last,early[1],late[2])], True, "conflict", None),
        }
        for name,(events,complete,status,expected) in variants.items():
            for candidates in (pair, pair[::-1]):
                for changes in (events, events[::-1]):
                    got = closing_change(nodes,blocked,candidates,[0,1],[9,10],changes,complete=complete)
                    need(got == dict(status=status,last_loss=expected,incident_link="unknown"), "Unsafe inference")
                    counts[name] += 1
    return dict(counts)


def probe(ledger, reg, check, step_id):
    from runtime.core import ToolExecutor
    ex = ToolExecutor(reg)
    calls = Counter()
    def fetch(tool, **args):
        calls[tool] += 1
        res = ex.execute(tool,args)
        need(res["success"] and not res["error"] and isinstance(res["observation"],str), "Tool error")
        return res["observation"]

    ns = ledger.namespace
    rs_text = fetch(check["tool"],**check["arguments"])
    ledger.append(SimpleNamespace(step_id=step_id,action_type="tool",action_name=check["tool"],
                                  action_input=check["arguments"],observation=rs_text,error=None))
    view = project(ledger)
    bound = anchor(ledger,view)
    need(bound and len(view["candidates"]) == 2, "Unbound placement pair")
    pair = [c["mechanism"] for c in view["candidates"]]
    info, = [i for c,i in ledger.evaluated if c.identity == CORDON+"@"+bound["target"]]
    domain = info["captured_placement_predicates"]
    app, rs, pod = bound["target"][4:], info["replicaset"], info["pod"]
    nodes = domain["nodes"]
    need(check["arguments"]["name"] == rs and check["arguments"]["namespace"] == ns, "Incorrect owner")
    controller = created(rs_text, ns, rs, app, pod)
    ages = []
    for mode in ({},{"output_wide":True},{"show_labels":True}):
        for query in ({},{"name":pod}):
            ages.append(pod_age(fetch("GetResources",namespace=ns,resource_type="pods",**query,**mode),pod))
    need(controller and all(ages) and bound["failure"] and all(x[1]-x[0]==2 for x in [controller]+ages),
         "Incomparable age precision")
    named_age = ages[1]
    deploy = fetch("DescribeResource",namespace=ns,resource_type="deployments",name=app)
    need(named(deploy, ns, app) and field(deploy,"NewReplicaSet").split()[0]==rs, "Workload mismatch")
    cluster = fetch("GetResources",resource_type="nodes",show_labels=True)
    need("LABELS" in cluster.splitlines()[0].split() and
         {l.split()[0] for l in cluster.splitlines()[1:] if l.strip()} == set(nodes), "Node list mismatch")
    pod_text = fetch("DescribeResource",namespace=ns,resource_type="pods",name=pod)
    need(pod_text == ledger.raw(check["basis"]), "Pod receipt changed")
    failed, = [l for l in pod_text.splitlines() if "FailedScheduling" in l]
    activity = Counter({key:0 for key in (
        "node_event_mutation_hint", "kubelet_target_or_failure", "kubelet_mutation_hint",
        "kube-scheduler_target_or_failure", "kube-scheduler_mutation_hint")})
    reasons = Counter()
    def status(node,service):
        text = fetch("CheckNodeServiceStatus",node_name=node,service_name=service)
        need(field(text,"Service")==service and field(text,"Node")==node, "Component not bound")
        activity[service+"_status"] += 1
        if pod in text or "FailedScheduling" in text:
            activity[service+"_target_or_failure"] += 1
        if re.search(r"(?i)\b(?:taints?|labels?|untainted|tainted|relabeled)\b", text):
            activity[service+"_mutation_hint"] += 1

    disabled = None
    for node in nodes:
        text = fetch("DescribeResource",resource_type="nodes",name=node)
        need(field(text,"Name")==node and field(text,"Labels") and field(text,"Taints"),"Missing state")
        activity["node_state"] += 1
        if node==bound["node"]:
            history = node_history(text,node)
            if history["status"] == "toward_disabled":
                disabled = history["rows"]["NodeNotSchedulable"]
        section = re.split(r"(?m)^Events:[ \t]*",text)
        need(len(section)==2,"Missing events section")
        for line in section[1].splitlines():
            if line.strip() and line.split()[0] not in {"<none>","Type","----"}:
                need(line.split()[0] in {"Normal","Warning"}, "Unclassified node event")
                reasons[line.split()[1]] += 1
                if re.search(r"taint|label",line,re.I):
                    activity["node_event_mutation_hint"] += 1
        status(node,"kubelet")
    # Native fixture exposes the scheduler on the control plane only.
    control = [l.split()[0] for l in cluster.splitlines()[1:]
               if l.strip() and set(l.split()[2].split(",")) & {"master","control-plane"}]
    need(len(control)==1,"Ambiguous control plane")
    status(control[0],"kube-scheduler")
    lists = Counter(observed=0,unknown=0,error=0)
    for namespace in sorted({ns,"default","kube-system"}):
        for mode in ({},{"output_wide":True},{"show_labels":True}):
            data = fetch("GetResources",resource_type="events",namespace=namespace,**mode)
            lists[response_status(data)] += 1
            if data.strip()==f"No resources found in {namespace} namespace.":
                lists["empty_message"] += 1
            if response_status(data) == "observed":
                lists["with_pod_name"] += int(pod in data)
    return dict(calls=dict(calls), activity=dict(activity), reasons=dict(reasons), event_lists=dict(lists),
                no_old_rs_displayed=field(deploy,"OldReplicaSets")=="<none>",
                failure_names_a_node=any(re.search(r"(?<![\w.-])"+re.escape(n)+r"(?![\w.-])",failed)
                                         for n in nodes),
                raw_age_difference=controller[0]-named_age[0],
                controller_minus_pod=gap(controller,named_age), spread=max(x[0] for x in ages)-min(x[0] for x in ages),
                controller_older_all=all(gap(controller,a)[0]>0 for a in ages),
                age_minus_failure=gap(named_age,bound["failure"]),
                disabled_minus_created=gap(disabled,controller),
                controls=controls(domain,pair))


def aggregate(rows):
    def total(k):
        totals = Counter()
        for r in rows:
            totals.update(r[k])
        return dict(totals)
    def histogram(k):
        return dict(Counter(str(r[k]) if r[k] is not None else "unknown" for r in rows))
    return dict(cases=len(rows), calls=total("calls"), activity=total("activity"),
                event_lists=total("event_lists"), node_event_reasons=total("reasons"),
                no_old_rs_displayed=sum(r["no_old_rs_displayed"] for r in rows),
                failure_names_a_node=sum(r["failure_names_a_node"] for r in rows),
                named_pod_vs_failure_overlap=sum(order(r["age_minus_failure"],0)=="overlap" for r in rows),
                controller_older_all_six=sum(r["controller_older_all"] for r in rows),
                displayed_controller_minus_pod_seconds=histogram("raw_age_difference"),
                controller_minus_pod_intervals=histogram("controller_minus_pod"),
                pod_age_range_seconds=histogram("spread"),
                disabled_age_minus_controller_age_seconds=histogram("disabled_minus_created"),
                synthetic_checks=total("controls"))


def main():
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        _,records = stage(Path(tmp))
        need(len(records)==139 and len({r[1] for r in records})==96, "Different panel")
        with engine(REPO) as rt:
            from runtime.core import OutputParser
            from tools.cloudops import create_k8s_tools, build_tool_registry
            rules = rt.component.load_rules()
            groups = {"offer":{}, "reuse":{}}
            traces = Counter()
            executions = 0
            for rec in records:
                (path,case,n,_,_,_),_ = first_submit(rec,OutputParser())
                trace = read(path)
                root = REPO/"benchmark/boutique"/case[0]/case[1]
                with metadata_canary(root) as report:
                    reg = build_tool_registry(create_k8s_tools(str(root),system="boutique",fault_category=case[0]))
                    ledger = PlacementLedger(trace["metadata"]["namespace"],rt.component,rules)
                    for step in trace["steps"][:n-1]:
                        if step["action_type"]=="tool":
                            ledger.append(SimpleNamespace(**step))
                    offers,reason = frontier(ledger,reg)
                    if reason=="reuse" or (reason=="offer" and offers[0]["goals"]==["owner_binding"]):
                        traces[reason] += 1
                        wire = owner_read(ledger,reg)
                        need(wire and (reason=="reuse" or wire["arguments"]==offers[0]["check"]["arguments"]),
                             "Owner probe mismatch")
                        result = probe(ledger,reg,wire,n)
                        executions += sum(result["calls"].values())
                        need(groups[reason].setdefault(case,result)==result,"Repeated case diverged")
                need(not report["label_read_attempts"],"Scoring data access")
        need(traces=={"offer":13,"reuse":7} and len(groups["offer"])==8 and len(groups["reuse"])==5
             and not groups["offer"].keys() & groups["reuse"].keys(), "Different cohorts")
        out = dict(histories=len(records), traces=dict(traces), paid_calls=0,
                   tool_executions_with_repeats=executions,
                   counts_unit="one replay per distinct case after checking repeats",
                   groups={k:aggregate(list(v.values())) for k,v in groups.items()})
    print(json.dumps(out,indent=2,sort_keys=True))


if __name__=="__main__":
    main()
