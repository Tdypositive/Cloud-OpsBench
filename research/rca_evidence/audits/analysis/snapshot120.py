"""Controlled public-snapshot checks, not a reconstruction of a model trajectory.

The fixture reader has the cache, the online policy only gets selected receipts.
No model, private archives, credentials, workflow dispatch or official scoring.
"""
import json
from pathlib import Path
from types import SimpleNamespace

from pydantic import BaseModel

from cdea_integrated import advance, verify
from pending_evidence import PendingLedger
from cdea_quiet_placement import PlacementLedger

ROOT = Path(__file__).resolve().parents[4]


class Describe(BaseModel):
    namespace: str
    resource_type: str
    name: str | None = None


class Dependencies(BaseModel):
    service_name: str


REG = {name: SimpleNamespace(args_schema=Describe) for name in ("GetResources", "DescribeResource")}
REG["GetServiceDependencies"] = SimpleNamespace(args_schema=Dependencies)


def cache(case):
    data = json.loads((ROOT / "benchmark" / case / "tool_cache.json").read_bytes())
    return [(k.partition(":")[0], json.loads(k.partition(":")[2]), v)
            for k, v in data.items() if ":{" in k]


def fetch(data, tool, **args):
    args = dict(args)
    if tool == "DescribeResource":
        args["resource_type"] = {"replicaset": "replicasets", "deployment": "deployments"}.get(
            args["resource_type"], args["resource_type"])
    matches = [row for row in data if row[:2] == (tool, args)]
    if len(matches) != 1:
        raise ValueError("Expected exactly one literal fixture response")
    return matches[0]


def run(prefix, data, ns, *, enabled, limit=2):
    """Both policies see the same seed. Then follow at most two new suggestions."""
    ledger = PendingLedger(ns) if enabled else PlacementLedger(ns)
    acq = SimpleNamespace(ledger=ledger, records=[], registry=REG)
    prompt = ""
    actions, extra = [], []

    def read(row):
        nonlocal prompt
        tool, args, raw = row
        ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1, action_type="tool",
                      action_input=args, action_name=tool, error=None, prompt=prompt,
                      observation=raw if isinstance(raw, str) else json.dumps(raw)))
        prompt = advance(acq, ledger.steps, address=True, pending=enabled)

    for row in prefix:
        read(row)
    before = ledger.state.get("pending", [])
    initial = set(ledger.state["H"])
    for _ in range(limit):
        record = acq.records[-1]
        if record["reason"] != "offer":
            break
        wire = record["packet"]["check"]
        actions.append(wire["arguments"].get("resource_type", wire["tool"]))
        extra.append(fetch(data, wire["tool"], **wire["arguments"]))
        read(extra[-1])
    trace = [vars(step) for step in ledger.steps]
    # Sentinel checks delivery on the next request. It is not a real submission.
    trace.append(dict(action_type="internal", step_id=len(trace)+1, prompt=prompt))
    verify(dict(steps=trace), ledger.entries, acq.records, address=True, pending=enabled)
    return dict(initial=initial, pending=before, actions=actions, after=ledger.state.get("pending", []), extra=extra,
                bm={c.identity for c, _ in ledger.evaluated if all(c.conditions[k] == "supported" for k in "BM")})


def compare(case, data, ns, prefix):
    old = run(prefix, data, ns, enabled=False)
    new = run(prefix, data, ns, enabled=True)
    if new["initial"] != old["initial"]:
        raise ValueError("Strict candidates changed before additional reads")
    drops = [run(prefix + new["extra"][:i] + new["extra"][i+1:], data, ns, enabled=False, limit=0)
             for i in range(len(new["extra"]))]
    # The result label enters only here, after both rollouts have ended.
    label = json.loads((ROOT / "process-label" / case / "milestone.json").read_bytes())["result"]
    key = label["root_cause"] + "@" + label["fault_object"]
    return dict(case=case, strict_initial=key in old["initial"],
                pending=any(row.get("candidate") == key or key in row.get("candidates", [])
                            for row in new["pending"]),
                original=old["actions"], proposed=new["actions"],
                bm_drop_one=[key in d["bm"] for d in drops],
                bm_before=key in old["bm"], bm_after=key in new["bm"],
                topology=[p["topology"] for p in new["after"] if "topology" in p])


def main():
    ns = "boutique"
    results = []
    for case in ("boutique/runtime/37", "boutique/startup/56"):
        data = cache(case)
        for pod in data:
            tool, args, raw = pod
            if tool != "DescribeResource" or args.get("resource_type") != "pods":
                continue
            # Sample every named Pod with an observed app label and available template.
            ledger = PendingLedger(ns)
            ledger.append(SimpleNamespace(step_id=1, action_type="tool", action_input=args,
                          action_name=tool, error=None, observation=raw))
            for _, obj in ledger.facts("pod"):
                app = (obj.get("labels") or {}).get("app")
                manifests = [r for r in data if r[:2] == ("GetAppYAML", {"app_name": app})]
                if len(manifests) == 1:
                    results.append(compare(case, data, ns, [pod, manifests[0]]))
    case = "boutique/service/6"
    data = cache(case)
    prefix = [fetch(data, "GetResources", namespace=ns, resource_type="services", name=""),
              fetch(data, "GetErrorLogs", namespace=ns, service_name="frontend"),
              fetch(data, "DescribeResource", namespace=ns, resource_type="services", name="checkoutservice"),
              fetch(data, "GetAppYAML", app_name="checkoutservice")]
    results.append(compare(case, data, ns, prefix))
    case = "boutique/infrastructure/22"
    data = cache(case)
    for row in data:
        if row[0] == "CheckNodeServiceStatus":
            results.append(compare(case, data, ns, [row]))
    changed = [r for r in results if r["original"] != r["proposed"]]
    return dict(prefixes=len(results), changed=len(changed),
                cases=[r for r in results if r["pending"] or r in changed],
                unchanged_without_target=sum(not r["pending"] and r not in changed for r in results))


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, indent=2))
