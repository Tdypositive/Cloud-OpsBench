"""Run the bounded workload-template discovery addition using the unified kernel."""

import argparse
from dataclasses import asdict, fields, replace
import json
from pathlib import Path
import re
from types import SimpleNamespace

import bound_template_online as route
from run_resource_quota import observed_pod_count_rejections
from run_pairs import client, load, require, save, sha
from exposure_catalog import prior_exposure

HERE = Path(__file__).resolve().parent
OUT = HERE / "results"
SOURCE = HERE.parent / "v3.1资源配额在线验收/results/fresh-pod-quota-20261207"
SEED = "v31-bound-template-live-20261207-v1"
kernel = route.kernel
r, core, common = kernel.r, kernel.core, kernel.common


def frozen_files():
    paths = (Path(__file__), Path(route.__file__), HERE / "验收协议.md", HERE / "exposure_catalog.py", Path(kernel.__file__),
             SOURCE / "plan.json", SOURCE / "live/trace.json", SOURCE / "named_template_audit.json",
             route.QUOTA / "quota_online.py", route.QUOTA / "named_template_audit.py")
    return kernel.previous.frozen_files() | {str(p): sha(p.read_bytes()) for p in paths}


def eligible(folder):
    if not observed_pod_count_rejections(folder):
        return False
    cached = load(folder / "tool_cache.json")
    return any(key.startswith("GetErrorLogs:") and "connect: connection refused" in str(value)
               for key, value in cached.items())


def prepare(folder, args):
    exposed = prior_exposure(common.STUDY, HERE)
    cases = []
    for path in (core.SOURCE / "benchmark/boutique/admission").iterdir():
        case = "boutique/admission/" + path.name
        if (not path.name.isdecimal() or case in exposed
                or not all((path / n).is_file() for n in ("tool_cache.json", "metadata.json", "raw_data/logs.json"))):
            continue
        if eligible(path):
            cases.append(case)
    require(cases, "No unused snapshot with the required observable input")
    case = min(cases, key=lambda c: sha(f"{SEED}:{c}".encode()))
    settings = r.Settings(tools=args.tools, models=args.models, goal=args.goal, review_format=args.review_format)
    folder.mkdir(parents=True, exist_ok=False)
    save(folder / "plan.json", {"case": case, "pool": sorted(cases), "excluded": sorted(exposed), "seed": SEED,
                                "controller_route": True, "template_route": args.template_route == "on",
                                "settings": asdict(settings), "files": frozen_files(), "model": common.SETTINGS,
                                "snapshots": common.snapshot_files(core.SOURCE, [{"case": case}]),
                                "proposal": "v3.1", "runtime_revision": "v3.1-r5"})
    print(json.dumps({"case": case, "pool": len(cases), "settings": asdict(settings)}), flush=True)


def checked(folder):
    p = load(folder / "plan.json")
    require(p["files"] == frozen_files() and p["model"] == common.SETTINGS and p["seed"] == SEED
            and p["snapshots"] == common.snapshot_files(core.SOURCE, [{"case": p["case"]}]), "Frozen data or policy changed")
    return p


def step(raw):
    values = {f.name: raw[f.name] for f in fields(core.StepRecord) if f.name in raw}
    return core.StepRecord(**({"prompt": "", "raw_model_output": ""} | values))


def fixture(checkpoint, enabled=True, cap=20, mutation=None):
    trace = load(SOURCE / "live/trace.json")
    saved = load(SOURCE / "named_template_audit.json")
    snap = core.Snapshot(core.SOURCE, saved["case"])
    earlier = [step(row) for row in trace["steps"] if row["action_type"] == "tool" and row["step_id"] <= checkpoint]
    named_service = next(row for row in trace["steps"] if row["step_id"] == 7)
    received = {core.action_key(named_service["action_name"], named_service["action_input"]): named_service["observation"]}
    for row in saved["actions"]:
        action = row["action"]
        require(row["evidence"]["observation_sha256"] == sha(row["raw"].encode()), "A saved scope receipt changed")
        received[core.action_key(action["tool"], action["arguments"])] = row["raw"]
    ledger = core.EvidenceLedger(snap.namespace)
    for raw in earlier[:-1]:
        ledger.append(raw)
    focus = earlier[-1]
    if mutation == "no_refusal":
        focus = replace(focus, observation=focus.observation.replace("connect: connection refused", "other failure"))
    if mutation == "ready_endpoints":
        focus = replace(focus, observation=re.sub(r"(?m)^Endpoints:[ \t]*\r?$",
                                                   "Endpoints: 10.64.1.1:7000", focus.observation))
    settings = r.Settings(tools=cap)
    state = core.CaseState("case", "boutique", trace["question"], metadata=trace["metadata"],
                           max_steps=settings.models, current_step=focus.step_id-1)
    tools = r.BudgetedTools(snap.registry, ledger, state, settings)
    tools.receipts.extend({"tool": item.action_name, "arguments": item.action_input} for item in earlier)
    touched = []

    def read(tool, args):
        signature = core.action_key(tool, args)
        require(signature in received and signature not in touched, "Unexpected or repeated archive query")
        touched.append(signature)
        return {"observation": received[signature], "error": None}

    tools.backend = SimpleNamespace(execute=read)
    agent = SimpleNamespace(model=SimpleNamespace(), remaining=23)
    hook = route.BoundTemplateASRS(ledger, tools, agent, snap.registry, "", settings=settings,
                                    review_model=agent.model, controller_route=True, template_route=enabled)
    hook.after_action(state, focus)
    require(tools.calls == len(earlier) + len(touched) <= cap, "Replay exceeded the actual budget")
    return {"archived_observations": len(touched), "discovery": hook.discoveries,
            "controller": hook.controller_runs, "notice": hook.quota_notices}


def verify(folder):
    checked(folder)
    result = {"before_service_description": fixture(5), "after_service_description": fixture(7),
              "disabled": fixture(5, enabled=False), "limited": fixture(5, cap=6),
              "no_refusal": fixture(5, mutation="no_refusal"), "ready_endpoints": fixture(7, mutation="ready_endpoints")}
    for name, count in (("before_service_description", 4), ("after_service_description", 3)):
        require(result[name]["archived_observations"] == count and result[name]["notice"], "Verified route did not close")
    require(all(not result[name]["archived_observations"] and not result[name]["notice"] for name
                in ("disabled", "limited", "no_refusal", "ready_endpoints")), "A route crossed a guard")
    save(folder / "replay.json", {"conditions": result, "new_tool_calls": 0, "new_model_calls": 0})
    print(json.dumps({k: v["archived_observations"] for k, v in result.items()}), flush=True)


def online(folder):
    plan = checked(folder)
    require((folder / "replay.json").is_file(), "Complete the archived replay before online execution")

    def hooks(*args, **kwargs):
        return route.BoundTemplateASRS(*args, **kwargs, controller_route=plan["controller_route"],
                                       template_route=plan["template_route"])

    with client() as sdk:
        run = kernel.dispatch(plan["case"], folder / "live", r.Settings(**plan["settings"]), sdk, hooks, route.QuotaContext)
    result = {"runtime": run}
    if plan["settings"]["goal"] == r.SNAPSHOT_GOAL:
        label = load(core.SOURCE / "benchmark" / plan["case"] / "metadata.json")["result"]
        result["official_score"] = common.prediction_scores(run["predictions"], label)
    save(folder / "scored.json", result)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("phase", choices=("prepare", "verify", "online"))
    p.add_argument("--run", required=True)
    p.add_argument("--template-route", choices=("on", "off"), default="on")
    p.add_argument("--goal", choices=(r.SNAPSHOT_GOAL, r.INCIDENT_GOAL), default=r.SNAPSHOT_GOAL)
    p.add_argument("--review-format", choices=("original", "short_reason"), default="original")
    p.add_argument("--tools", type=int, default=20)
    p.add_argument("--models", type=int, default=30)
    args = p.parse_args()
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.run), "Use a simple unique run name")
    {"prepare": lambda folder: prepare(folder, args), "verify": verify, "online": online}[args.phase](OUT / args.run)
