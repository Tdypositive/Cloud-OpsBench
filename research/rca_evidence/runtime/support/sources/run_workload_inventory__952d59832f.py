"""Freeze the r6 workload-inventory pilot, replay its trigger, and run one cold case."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import re
from types import SimpleNamespace

import workload_inventory_online as route
from exposure_catalog import prior_exposure
from run_bound_template import frozen_files as prior_files, step
from run_pairs import client, load, require, save, sha
from run_resource_quota import observed_pod_count_rejections


HERE = Path(__file__).resolve().parent
OUT = HERE / "results"
ARCHIVE = route.PRIOR / "results/bound-template-live-20261207"
TRACE = ARCHIVE / "live/trace.json"
AUDIT = ARCHIVE / "missed_workload_read_audit.json"
SEED = "v31-workload-inventory-live-20261207-v1"
kernel = route.kernel
r, core, common = kernel.r, kernel.core, kernel.common


def frozen_files():
    paths = (Path(__file__), Path(route.__file__), HERE / "验收协议.md", TRACE, AUDIT,
             ARCHIVE / "live/advice.json", route.PRIOR / "run_bound_template.py")
    return prior_files() | {str(path): sha(path.read_bytes()) for path in paths}


def prepare(folder, args):
    exposed = prior_exposure(common.STUDY, HERE)
    cases = []
    for path in (core.SOURCE / "benchmark/boutique/admission").iterdir():
        case = f"boutique/admission/{path.name}"
        if (path.name.isdecimal() and case not in exposed
                and all((path / name).is_file() for name in ("metadata.json", "tool_cache.json", "raw_data/logs.json"))
                and observed_pod_count_rejections(path)):
            cases.append(case)
    require(cases, "No unused snapshot with observed Pod-count rejection")
    case = min(cases, key=lambda value: sha(f"{SEED}:{value}".encode()))
    settings = r.Settings(tools=args.tools, models=args.models)
    plan = {"case": case, "pool": sorted(cases), "excluded": sorted(exposed), "seed": SEED,
            "settings": asdict(settings), "controller_route": True, "template_route": True,
            "workload_route": args.workload_route == "on", "files": frozen_files(), "model": common.SETTINGS,
            "snapshots": common.snapshot_files(core.SOURCE, [{"case": case}]),
            "proposal": "v3.1", "runtime_revision": "v3.1-r6"}
    folder.mkdir(parents=True, exist_ok=False)
    save(folder / "plan.json", plan)
    print(json.dumps({"case": case, "eligible": len(cases), "settings": plan["settings"]}), flush=True)


def checked(folder):
    plan = load(folder / "plan.json")
    require(plan["files"] == frozen_files() and plan["seed"] == SEED and plan["model"] == common.SETTINGS
            and plan["snapshots"] == common.snapshot_files(core.SOURCE, [{"case": plan["case"]}]),
            "Frozen source, input, or model settings changed")
    return plan


def fixture(*, enabled=True, limit=20, models_left=29, ambiguous=False):
    trace, audit = load(TRACE), load(AUDIT)
    require(audit["trace_sha256"] == sha(TRACE.read_bytes()) and audit["finding"]["status"] == "supported",
            "Stored follow-ups do not match a verified replay prefix")
    snap = core.Snapshot(core.SOURCE, audit["case"])
    prefix = [step(row) for row in trace["steps"] if row["action_type"] == "tool"
              and row["step_id"] < audit["originally_advised_round"]]
    focus = prefix[-1]
    received = {}
    for item in audit["readouts"]:
        action, evidence, raw = item["check"], item["evidence"], item["observation"]
        require(evidence["status"] == "observed" and evidence["observation_sha256"] == sha(raw.encode()),
                "Stored observation changed")
        if ambiguous and action["tool"] == "GetResources":
            raw, changed = re.subn(r"(?m)^(\S+[ \t]+)([1-9]\d*)/\2(?=[ \t])", r"\g<1>0/\2", raw, count=1)
            require(changed == 1 and len(route.incomplete_deployments(raw)) == 2, "Cannot construct ambiguous inventory")
        received[core.action_key(action["tool"], action["arguments"])] = raw

    settings = r.Settings(tools=limit)
    state = core.CaseState("case", "boutique", trace["question"], metadata=trace["metadata"],
                           max_steps=settings.models, current_step=focus.step_id - 1)
    ledger = core.EvidenceLedger(snap.namespace)
    for record in prefix[:-1]:
        ledger.append(record)
    tools = r.BudgetedTools(snap.registry, ledger, state, settings)
    tools.receipts.extend({"tool": row.action_name, "arguments": row.action_input} for row in prefix)
    replayed = []

    def read(tool, args):
        signature = core.action_key(tool, args)
        require(signature in received and signature not in replayed, "Unexpected or repeated replay query")
        replayed.append(signature)
        return {"observation": received[signature], "error": None}

    tools.backend = SimpleNamespace(execute=read)
    agent = SimpleNamespace(model=None, remaining=models_left)
    hook = route.WorkloadInventoryASRS(ledger, tools, agent, snap.registry, "", settings=settings,
                                         review_model=None, controller_route=True, template_route=True,
                                         workload_route=enabled)
    hook.after_action(state, focus)
    require(len(prefix) + len(replayed) == tools.calls <= limit, "Replay violated budget accounting")
    return {"replayed_observations": len(replayed), "routes": hook.controller_runs, "notices": hook.quota_notices}


def verify(folder):
    checked(folder)
    results = {"enabled": fixture(), "disabled": fixture(enabled=False), "tool_budget": fixture(limit=3),
               "model_budget": fixture(models_left=1),
               "multiple_under_ready": fixture(ambiguous=True)}
    expected = {"enabled": (3, "quota_verified"), "disabled": (0, None), "tool_budget": (0, "shared_budget"),
                "model_budget": (0, "shared_budget"),
                "multiple_under_ready": (1, "multiple_under_ready")}
    for name, (count, status) in expected.items():
        result = results[name]
        require(result["replayed_observations"] == count and bool(result["notices"]) == (name == "enabled"),
                f"Replay disagrees with expected calls or verified notice: {name}")
        statuses = [event["status"] for event in result["routes"] if event.get("route_kind") == route.ROUTE_KIND]
        require(statuses == ([status] if status else []), f"Unexpected workload route status: {name}")
    save(folder / "replay.json", {"conditions": results, "new_tool_calls": 0, "new_model_calls": 0})
    print(json.dumps({k: v["replayed_observations"] for k, v in results.items()}), flush=True)


def online(folder):
    plan = checked(folder)
    require((folder / "replay.json").is_file(), "Complete the archived replay before new online execution")

    def hooks(*args, **kwargs):
        flags = {key: plan[key] for key in ("controller_route", "template_route", "workload_route")}
        return route.WorkloadInventoryASRS(*args, **kwargs, **flags)

    with client() as sdk:
        run = kernel.dispatch(plan["case"], folder / "live", r.Settings(**plan["settings"]), sdk, hooks, route.QuotaContext)
    label = load(core.SOURCE / "benchmark" / plan["case"] / "metadata.json")["result"]
    result = {"runtime": run, "official_score": common.prediction_scores(run["predictions"], label)}
    save(folder / "scored.json", result)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "verify", "online"))
    parser.add_argument("--run", required=True)
    parser.add_argument("--workload-route", choices=("on", "off"), default="on")
    parser.add_argument("--tools", type=int, default=20)
    parser.add_argument("--models", type=int, default=30)
    args = parser.parse_args()
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.run), "Use a simple unique run name")
    {"prepare": lambda folder: prepare(folder, args), "verify": verify, "online": online}[args.phase](OUT / args.run)
