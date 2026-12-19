"""Offline matched applications only. No cross-case data enters the agent."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace
from replay_link_context import ROOT, build_tool_registry, create_k8s_tools, json
from asrs_performance import alert_rows, performance_conditions
from performance_code_scope import listed_paths
from cdea_comparison_inputs import resource_configuration
from evidence_ledger import EvidenceLedger
from observation_helpers import response_status
from tools.cloudops import SYSTEM_CONFIG


def observe(directory):
    family = directory.parent.name
    ns = SYSTEM_CONFIG["boutique"]["default_namespace"]
    registry = build_tool_registry(create_k8s_tools(
        str(directory), system="boutique", fault_category=family))

    def read(tool, **args):
        try:
            with redirect_stdout(StringIO()):
                raw = registry[tool]._run(**args)
            return str(raw) if response_status(raw) == "observed" else ""
        except (ValueError, KeyError, TypeError, OSError):
            return ""

    alerts = read("GetAlerts")
    rows = alert_rows(alerts) or []
    targets = sorted({r["target"] for r in rows if r.get("cpu_signal")})
    for target in targets:
        app = target.split("/", 1)[1]
        ledger = EvidenceLedger(ns)

        def record(tool, raw, **args):
            ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,
                action_name=tool, action_input=args, observation=raw,
                error=None if raw else "unverified"))
            return raw

        def fetch(tool, **extra):
            args = dict(app_name=app, **extra)
            return record(tool, read(tool, **args), **args)

        record("GetAlerts", alerts)
        manifest = fetch("GetAppYAML")
        config = resource_configuration(manifest, ns, app)
        cpu = [{k:v for k,v in row.items() if k.endswith("_cpu_cores")} for row in config]
        paths = listed_paths(fetch("ListCodeFiles"), app)
        files = {p:fetch("GetSourceCode",file_path=p) for p in paths or []}
        candidate, info = performance_conditions(ledger,
            dict(root_cause="pod_cpu_overload", fault_object=target), observable=True)
        complete = info["performance_code_scope"]["status"] == "all_listed_sources_observed"
        ready = info["semantic_review_readiness"]
        assert not ready["native_acceptance_authorized"]
        yield dict(target=target, cpu=cpu if cpu and all(cpu) else None,
                   files=files if complete and files and all(files.values()) else None,
                   readiness=ready["status"], bound=candidate.conditions["B"]=="supported",
                   latency=bool(info.get("mechanism_indication",{}).get("latency_increases")))


def compare(a,b):
    result = Counter(pairs=1)
    if a["cpu"] and b["cpu"]:
        result["cpu_comparable"] += 1
        result["cpu_same"] += a["cpu"] == b["cpu"]
    x,y = a["files"],b["files"]
    if x and y:
        result["sources_comparable"] += 1
        result["same_inventory"] += x.keys() == y.keys()
        result["same_source"] += x == y
        shared = x.keys() & y.keys()
        result["changed_shared_file"] += any(x[k] != y[k] for k in shared)
        result["shared_files"] += len(shared)
        result["changed_files"] += sum(x[k] != y[k] for k in shared)
    return result


def main():
    frozen = {}
    for family in ("performance","codedefect"):
        for cache in sorted((ROOT/"benchmark/boutique"/family).glob("*/tool_cache.json")):
            frozen[family,cache.parent.name] = list(observe(cache.parent))
    groups = defaultdict(Counter)
    matches = defaultdict(list)
    for (family,key),rows in frozen.items():
        if not rows:
            continue
        label = json.loads((ROOT/"process-label/boutique"/family/key/"milestone.json").read_text())["result"]
        stats = groups[family]
        stats["cases"] += 1
        stats["label_"+label["root_cause"]] += 1
        for row in rows:
            stats["targets"] += 1
            stats["target_match"] += row["target"] == label["fault_object"]
            for k in ("bound","latency","files","cpu"):
                stats[k] += bool(row[k])
            stats[row["readiness"]] += 1
            stats["source_chars"] += sum(map(len,(row["files"] or {}).values()))
            stats["file_count"] += len(row["files"] or {})
            matches[family,row["target"]].append(row)
    pairs = Counter()
    for (family,target),rows in list(matches.items()):
        if family == "codedefect":
            for row in rows:
                for control in matches.get(("performance",target),[]):
                    pairs.update(compare(control,row))
    print("TOTAL", json.dumps(dict(scanned=len(frozen),groups=groups,matched=pairs),sort_keys=True))
    assert len(frozen)==127 and sum(c["cases"] for c in groups.values())==27


if __name__ == "__main__":
    main()
