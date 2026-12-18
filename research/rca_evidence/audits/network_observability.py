"""Offline capability probe, never used to choose a live action.
Only the native tool registry supplies observations. Time overlap compares
displayed clocks only, since the alert timezone is unspecified.
"""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"agents/cloudops_skill_agent"))
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
from performance_context_sources import log_context
from tools.cloudops import create_k8s_tools, build_tool_registry, SYSTEM_CONFIG

STAMP = re.compile(r"^(\d{4}-\d\d-\d\d)T(\d\d:\d\d:\d\d)")
METRIC = re.compile(r"\b(?:rtt|srtt|packet[_ -]?loss|round.trip.time|netem|tc qdisc|ping statistics)\b", re.I)
TRACE = re.compile(r'(?i)"(?:trace[_-]?id|x-request-id|http\.req\.id|request[_-]?id)"\s*:\s*"([a-f0-9-]{16,64})"')
FAIL = re.compile(r"timeout|timed out|deadline exceeded|unavailable|connection reset", re.I)


def inspect(directory):
    registry = build_tool_registry(create_k8s_tools(str(directory), system="boutique", fault_category="performance"))
    calls = Counter()
    def read(tool, **args):
        calls[tool] += 1
        with redirect_stdout(StringIO()):
            return registry[tool]._run(**args)
    alerts = read("GetAlerts")
    if isinstance(alerts,str):
        alerts = json.loads(alerts)
    windows = {tuple(a["time_range"].split(" ~ ")) for a in alerts["alerts"] if "time_range" in a}
    def aligned(s):
        m = STAMP.match(s)
        return bool(m and any(a <= " ".join(m.groups()) <= b for a,b in windows))

    cfg = SYSTEM_CONFIG["boutique"]
    ns = cfg["default_namespace"]
    stats = Counter()
    ids = defaultdict(set)
    for app in sorted(cfg["log_services"]):
        raw = read("GetRecentLogs",namespace=ns,service_name=app)
        errors = read("GetErrorLogs",namespace=ns,service_name=app)
        summary = log_context(str(errors), summary=True)
        stats["validated_summary"] += summary["status"]=="positive_error_summary"
        stats["summary_with_signal"] += bool(summary["signals"])
        for signal in summary["signals"]:
            stats["summary_"+signal] += 1
        if isinstance(raw,list):
            stats["recent_services"] += 1
            stats["proxy_headers"] += int("From istio-proxy logs:" in raw)
            lines = [x for x in raw if STAMP.match(x)]
            stats["timestamped"] += len(lines)
            inside = [x for x in lines if aligned(x)]
            if len(windows)==1:
                start, end = next(iter(windows))
                stats["recent_before"] += sum(" ".join(STAMP.match(x).groups()) < start for x in lines)
                stats["recent_after"] += sum(" ".join(STAMP.match(x).groups()) > end for x in lines)
            stats["in_window"] += len(inside)
            stats["in_window_services"] += bool(inside)
            stats["in_window_failures"] += sum(bool(FAIL.search(x)) for x in inside)
            for line in inside:
                for key in TRACE.findall(line):
                    if len(set(key)) > 2:
                        ids[key].add(app)
        try:
            data = json.loads(errors) if isinstance(errors,str) else errors
            if isinstance(data,str):
                data = json.loads(data)
        except ValueError:
            data = {}
        for pattern in data.get("patterns",[]) if isinstance(data,dict) else []:
            sample = pattern.get("sample","")
            stats["error_samples"] += 1
            stats["sample_in_window"] += aligned(sample)
            if aligned(sample):
                for signal in log_context([sample])["signals"]:
                    stats["window_sample_"+signal] += 1
            if aligned(sample):
                for key in TRACE.findall(sample):
                    if len(set(key)) > 2:
                        ids[key].add(app)
        stats["log_metric_hits"] += bool(METRIC.search(str(raw)+" "+str(errors)))
    stats["shared_request_ids"] = sum(len(v)>1 for v in ids.values())
    nodes = read("GetClusterConfiguration")
    nodes = json.loads(nodes) if isinstance(nodes,str) else nodes
    for entry in nodes["nodes"]:
        node = entry["name"]
        raw = read("DescribeResource",resource_type="nodes",name=node,namespace=ns)
        stats["node_metric_hits"] += bool(METRIC.search(str(raw)))
        for service in ("kubelet","containerd","kube-proxy","kube-scheduler"):
            raw = read("CheckNodeServiceStatus",node_name=node,service_name=service)
            stats["node_metric_hits"] += bool(METRIC.search(str(raw)))
            stats["node_status_records"] += "Active:" in str(raw)
    table = read("GetResources",namespace=ns,resource_type="services")
    for line in table.splitlines()[1:]:
        parts = line.split()
        if not parts or parts[0] not in cfg["connectivity_services"]:
            continue
        for port in re.findall(r"\b(\d+)/TCP",line):
            value = str(read("CheckServiceConnectivity",namespace=ns,service_name=parts[0],port=int(port)))
            stats["tcp_success"] += "Connection Succeeded" in value
            stats["tcp_metric_hits"] += bool(METRIC.search(value) or re.search(r"\d+(?:\.\d+)?\s*ms\b",value))
    stats["alert_metric_hits"] += bool(METRIC.search(str(alerts)))
    return dict(case=directory.name, stats=stats, calls=calls)


def main():
    root = ROOT/"benchmark/boutique/performance"
    rows = [inspect(p.parent) for p in sorted(root.glob("*/tool_cache.json"))]
    assert len(rows)==29
    totals, calls = Counter(),Counter()
    for r in rows:
        totals.update(r["stats"])
        calls.update(r["calls"])
        print("CASE",r["case"],json.dumps({k:v for k,v in r["stats"].items() if v},sort_keys=True))
    print("COVERAGE",json.dumps({k:sum(bool(r["stats"].get(k)) for r in rows)
                                for k in sorted(totals)}))
    print("TOTAL",json.dumps(totals,sort_keys=True))
    print("CALLS",json.dumps(calls,sort_keys=True))


if __name__=="__main__":
    main()

