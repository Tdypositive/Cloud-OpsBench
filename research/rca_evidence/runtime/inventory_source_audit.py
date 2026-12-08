"""Offline inventory source audit; never imported by diagnostic algorithms.

Distinguish missing capture, blank capture, table observations and native
fallbacks. The audit reads only public recorded inputs and the native snapshot
adapter; it never reads labels, submits a diagnosis or contacts a provider.
No raw response or Secret name/value is exported.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from benchmark_evidence_audit import case_paths, parsed_queries, inventory_query
from observation_helpers import response_status

ROOT = Path(__file__).resolve().parents[3]
RESOURCE_TYPES = ("secrets", "serviceaccounts", "resourcequotas")
# The native adapter canonicalizes resourcequotas to singular resourcequota.
# Audit both capture spellings without changing the native adapter.
RESOURCE_ALIASES = {
    "secrets": ("secrets", "secret"),
    "serviceaccounts": ("serviceaccounts", "serviceaccount", "sa"),
    "resourcequotas": ("resourcequotas", "resourcequota"),
}


def inventory_status(raw):
    if raw is None:
        return "null_capture"
    if not isinstance(raw, str):
        return "non_table_capture"
    if not raw.strip():
        return "blank_capture"
    status = response_status(raw)
    if status != "observed":
        return "unverified_return" if status == "unknown" else "error_return"
    lines = [line.split() for line in raw.splitlines() if line.strip()]
    if not lines or lines[0][:1] != ["NAME"]:
        return "non_table_capture"
    if len(lines) == 1:
        return "header_only"
    if any(len(line) != len(lines[0]) for line in lines[1:]):
        return "malformed_table"
    return "populated_table"


def captured_plain(cache, kind, namespace):
    rows = [raw for tool,args,raw in parsed_queries(cache)
            if tool=="GetResources" and args.get("resource_type") in RESOURCE_ALIASES[kind]
            and args.get("namespace")==namespace and inventory_query(args)
            and not any(args.get(flag) for flag in ("show_labels","output_wide","output_yaml"))]
    return combined_capture_status(rows)


def raw_plain(raw, kind, namespace):
    commands = [f"kubectl get {alias} -n {namespace}" for alias in RESOURCE_ALIASES[kind]]
    return combined_capture_status([raw[command] for command in commands if command in raw])


def combined_capture_status(rows):
    if not rows:
        return "not_captured"
    states = {inventory_status(raw) for raw in rows}
    if len(states)!=1 or any(raw!=rows[0] for raw in rows[1:]):
        return "conflicting_capture"
    return next(iter(states))


def probe(root, *, category=None):
    from adapters import engine
    summary = {kind: Counter() for kind in RESOURCE_TYPES}
    raw_summary = {kind: Counter() for kind in RESOURCE_TYPES}
    native_summary = {kind: Counter() for kind in RESOURCE_TYPES}
    cross = {kind: Counter() for kind in RESOURCE_TYPES}
    rows=[]
    with engine(root):
        from tools.snapshot import KubernetesTools
        for path,case in case_paths(root,"boutique"):
            if category is not None and case.split("/")[1]!=category:
                continue
            cache=json.loads(path.read_bytes())
            raw_path=path.parent/"raw_data/k8s_states.json"
            raw=json.loads(raw_path.read_bytes()) if raw_path.is_file() else {}
            native=KubernetesTools(str(path.parent),system="boutique",namespace="boutique")
            result={}
            for kind in RESOURCE_TYPES:
                capture=captured_plain(cache,kind,"boutique")
                original=raw_plain(raw,kind,"boutique")
                try:
                    value=native.GetResources(resource_type=kind,namespace="boutique")
                    returned=inventory_status(value)
                except (TypeError,ValueError):
                    returned="native_exception"
                summary[kind][capture]+=1
                raw_summary[kind][original]+=1
                native_summary[kind][returned]+=1
                cross[kind][capture+"->"+returned]+=1
                result[kind]={"cache":capture,"raw":original,"native":returned}
            rows.append({"case":case,"inventories":result})
    if not rows:
        raise ValueError("No cases for inventory audit")
    return {"schema":2,"scope":"offline_inventory_source_availability_not_absence_or_diagnosis",
            "cases":len(rows),"category":category,"cache_statuses":summary,
            "raw_capture_statuses":raw_summary,"native_return_statuses":native_summary,
            "cache_to_native":cross,"case_rows":rows,"live_model_requests":0}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data-root",type=Path,default=ROOT)
    p.add_argument("--category")
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    report=probe(args.data_root,category=args.category)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open("x",encoding="utf-8") as f:
        json.dump(report,f,ensure_ascii=False,sort_keys=True,indent=2)
    print(json.dumps({k:v for k,v in report.items() if k!="case_rows"},sort_keys=True))


if __name__=="__main__":
    main()
