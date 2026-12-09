"""Freeze and run the v3.1 resource quota revision."""

import argparse
from dataclasses import asdict, fields
import json
from pathlib import Path
import re
from types import SimpleNamespace

import runtime_kernel as kernel
from quota_online import ObservedQuotaASRS, QuotaContext
from quota_by_dimension import POD_QUOTA
from run_pairs import client, load, require, save, sha

HERE = Path(__file__).resolve().parent
OUT = HERE / "results"
r, core, common = kernel.r, kernel.core, kernel.common
CHECK = HERE.parent / "控制器补查新前缀对照/results"
SEED = "v31-pod-quota-live-20261207"


def files():
    live_files = (Path(__file__), Path(kernel.__file__), HERE / "quota_online.py", HERE / "验收协议.md",
                  HERE.parent / "Pod数量配额核验预实验/quota_by_dimension.py",
                  HERE.parent / "Pod数量配额核验预实验/results/summary.json", CHECK / "summary.json")
    return kernel.previous.frozen_files() | {str(path): sha(path.read_bytes()) for path in live_files}


def observed_pod_count_rejections(path):
    for key, text in load(path / "tool_cache.json").items():
        if not key.startswith("DescribeResource:") or not isinstance(text, str):
            continue
        args = json.loads(key.partition(":")[2])
        if args.get("resource_type") not in ("replicaset", "replicasets") or args.get("namespace") != "boutique":
            continue
        events = [row.casefold() for row in text.splitlines() if re.match(r"\s*Warning\s+FailedCreate\b", row)]
        if events and all("exceeded quota" in row and all(f"{value}: pods=" in row for value in ("requested", "used", "limited"))
                          for row in events):
            return True
    return False


def prepare(folder, args):
    known = core.prior.previously_exposed()
    choices = []
    for path in (core.SOURCE / "benchmark/boutique/admission").iterdir():
        key = f"boutique/admission/{path.name}"
        if (path.name.isdecimal() and key not in known
                and all((path / f).is_file() for f in ("metadata.json", "tool_cache.json", "raw_data/logs.json"))
                and observed_pod_count_rejections(path)):
            choices.append(key)
    require(choices, "No unused Pod quota observation")
    case = min(choices, key=lambda name: sha(f"{SEED}:{name}".encode()))
    settings = r.Settings(tools=args.tools, models=args.models, goal=args.goal, review_format=args.review_format)
    folder.mkdir(parents=True, exist_ok=False)
    save(folder / "plan.json", {"case": case, "pool": sorted(choices), "excluded": sorted(known), "seed": SEED,
                                "files": files(), "snapshots": common.snapshot_files(core.SOURCE, [{"case": case}]),
                                "controller_route": args.controller_route == "on", "settings": asdict(settings),
                                "model": common.SETTINGS, "proposal": "v3.1", "runtime_revision": "v3.1-r4"})
    print(json.dumps({"case": case, "eligible": len(choices), "settings": asdict(settings)}), flush=True)


def checked(folder):
    plan = load(folder / "plan.json")
    require(plan["files"] == files() and plan["model"] == common.SETTINGS and plan["seed"] == SEED
            and plan["snapshots"] == common.snapshot_files(core.SOURCE, [{"case": plan["case"]}]),
            "Frozen inputs changed")
    return plan


def archived_step(raw):
    data = {f.name: raw[f.name] for f in fields(core.StepRecord) if f.name in raw}
    return core.StepRecord(**({"prompt": "", "raw_model_output": ""} | data))


def fixture(arm, available):
    root = CHECK / "boutique_admission_40" / arm
    trace = load(root / "trace.json")
    routes = load(root / "routing.json")["controller"]
    actual = {}
    for event in routes:
        for result in event.get("unified_followups", ()):
            check, evidence = result["action"], result["evidence"]
            require(evidence["observation_sha256"] == sha(result["observation"].encode()), "Archived factual return changed")
            actual[core.action_key(check["tool"], check["arguments"])] = result
    snap = core.Snapshot(core.SOURCE, "boutique/admission/40")
    ledger = core.EvidenceLedger(snap.namespace)
    settings = r.Settings()
    state = core.CaseState("case", "boutique", trace["question"], metadata=trace["metadata"], max_steps=settings.models)
    tools = r.BudgetedTools(snap.registry, ledger, state, settings)
    touched = []

    def execute(tool, args):
        key = core.action_key(tool, args)
        require(key in actual and key not in touched, "Unexpected replay choice")
        touched.append(key)
        return {"observation": actual[key]["observation"], "error": actual[key]["evidence"]["error"]}

    tools.backend = SimpleNamespace(execute=execute)
    agent = SimpleNamespace(model=SimpleNamespace(), remaining=available)
    hooks = ObservedQuotaASRS(ledger, tools, agent, snap.registry, "", settings=settings, review_model=agent.model,
                               controller_route=arm == "on")
    stop = 3 if arm == "on" else 7
    for raw in trace["steps"]:
        if raw["step_id"] > stop:
            break
        if raw["action_type"] == "tool":
            state.current_step = raw["step_id"]-1
            hooks.after_action(state, archived_step(raw))
    return {"replayed_followups": len(touched), "quota_notices": hooks.quota_notices,
            "evidence": hooks.controller_evidence}


def verify(folder):
    checked(folder)
    on, off, limited = fixture("on", 10), fixture("off", 10), fixture("on", 1)
    require(on["replayed_followups"] == 2 and off["replayed_followups"] == limited["replayed_followups"] == 0,
            "Route or budget guard differed")
    for item in (on, off):
        notice, = item["quota_notices"]
        require(notice["candidate"]["root_cause"] == POD_QUOTA
                and item["evidence"]["finding"]["details"]["incident_link"] == "unverified",
                "Observed Pod quota scope was lost")
    require(not limited["quota_notices"], "Unverified observations generated a ready candidate")
    save(folder / "verification.json", {"auto": on, "manual": off, "limited": limited, "new_tools": 0, "new_models": 0})
    print(json.dumps({"auto_proof_at": on["quota_notices"][0]["step"], "manual_proof_at": off["quota_notices"][0]["step"]}), flush=True)


def online(folder):
    plan = checked(folder)
    require((folder / "verification.json").is_file(), "Replay the inputs before calling Qwen")

    def hooks(*args, **kwargs):
        return ObservedQuotaASRS(*args, **kwargs, controller_route=plan["controller_route"])

    with client() as sdk:
        result = kernel.dispatch(plan["case"], folder / "live", r.Settings(**plan["settings"]), sdk, hooks, QuotaContext)
    record = {"result": result}
    if result["settings"]["goal"] == r.SNAPSHOT_GOAL:
        truth = load(core.SOURCE / "benchmark" / plan["case"] / "metadata.json")["result"]
        record["official_score"] = common.prediction_scores(result["predictions"], truth)
    save(folder / "scored.json", record)
    print(json.dumps(record, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("phase", choices=("prepare", "verify", "online"))
    p.add_argument("--run", required=True)
    p.add_argument("--controller-route", choices=("on", "off"), default="on")
    p.add_argument("--goal", choices=(r.SNAPSHOT_GOAL, r.INCIDENT_GOAL), default=r.SNAPSHOT_GOAL)
    p.add_argument("--review-format", choices=("original", "short_reason"), default="original")
    p.add_argument("--tools", type=int, default=20)
    p.add_argument("--models", type=int, default=30)
    args = p.parse_args()
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.run), "Use a simple unique run name")
    folder = OUT / args.run
    if args.phase == "prepare":
        prepare(folder, args)
    else:
        (verify if args.phase == "verify" else online)(folder)
