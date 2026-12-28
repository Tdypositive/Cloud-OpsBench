"""Previously inspected development snapshots. Tool sequence fixed for all cases.
Is exact object mention enough to choose a *channel*? No inference or exposure of new cases.
"""
from collections import defaultdict
from ipaddress import ip_address
from evidence_questions97 import tokens, inventory
from observation_helpers import response_status
from cdea_actions import validated_arguments
from tools.cloudops import create_k8s_tools, build_tool_registry
from tools.snapshot import normalize_resource_type
from service_controls96 import CASES
from adapters import REPO
from branch_ledger import need


def actions(names, reg, ns):
    for name in sorted(names):
        for tool, params in (
            ("DescribeResource", dict(namespace=ns, resource_type="services", name=name)),
            ("GetAppYAML", dict(app_name=name)),
            ("GetServiceDependencies", dict(service_name=name)),
        ):
            if validated_arguments(tool, params, reg, ns) is not None:
                yield tool, params


def identifiers(table, services, words):
    """Observed, unique address within one inventory. No inference of past IP ownership."""
    addresses = defaultdict(set)
    lines = table.splitlines()
    if lines[0].split()[:3] != ["NAME", "TYPE", "CLUSTER-IP"]:
        return set()
    for line in lines[1:]:
        fields = line.split()
        if len(fields) < 3 or fields[0] not in services:
            return set()
        try:
            addr = str(ip_address(fields[2]))
        except ValueError:
            continue
        addresses[addr].add(fields[0])
    return {name for addr, names in addresses.items() if addr in words and len(names) == 1
            for name in names}


def prepare():
    out = []
    ns = "boutique"
    cases = [("service", str(i)) for i in CASES] + [("performance", "24")]
    for cat, case in cases:
        reg = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/cat/case), fault_category=cat))
        def query(t, a):
            return dict(action_type="tool", action_name=t, action_input=a,
                        observation=str(reg[t]._run(**a)))
        alerts = query("GetAlerts", {})
        logs = query("GetErrorLogs", dict(namespace=ns, service_name="frontend"))
        table = query("GetResources", dict(namespace=ns, resource_type="services"))
        _, services = inventory(table, ns, normalize_resource_type)
        # Exclude the initial reporting object, not any service-specific constant.
        other = set(services) - {logs["action_input"]["service_name"]}
        words = tokens(alerts["observation"]) | tokens(logs["observation"])
        literal = other & words
        candidates = literal | (other & identifiers(table["observation"], services, words))
        trials = [query(t,a) for t,a in actions(candidates, reg, ns)]
        out.append((cat,case,[alerts,logs,table],literal,candidates,trials))
    return out


def score_controls(controls):
    from evaluation import load_process_annotation, agent_trajectory, evaluate_trajectory
    rows = []
    for cat, case, prefix, literal, names, trials in controls:
        ann = load_process_annotation(REPO/"process-label/boutique"/cat, case)
        def credit(steps):
            v = evaluate_trajectory(ann, agent_trajectory(dict(steps=steps)))
            return set(v.established_ids) - set(v.manual_review_milestones)
        base = credit(prefix)
        gains = {}
        for step in trials:
            tool = step["action_name"]
            row = gains.setdefault(tool, dict(queries=0, usable=0, gain=0))
            row["queries"] += 1
            if response_status(step["observation"]) == "observed":
                row["usable"] += 1
                row["gain"] += int(bool(credit(prefix+[step])-base))
        need(len(gains) <= 3, "Invalid channel")
        rows.append(dict(case=cat+"/"+case, literal=len(literal), targets=len(names), channels=gains))
    return rows
