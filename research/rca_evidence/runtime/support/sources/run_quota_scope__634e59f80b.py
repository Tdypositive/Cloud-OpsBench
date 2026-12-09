"""Verify scope recovery from historical reviews and two fresh controller snapshots."""

import argparse
from dataclasses import asdict, fields
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
V31 = HERE.parent / "v3.1统一诊断入口"
PAIRED = HERE.parent / "统一入口配对预实验"
OUT = HERE / "results"
SEED = "v31-cpu-quota-scope-pilot-20261206"
sys.path.insert(0, str(V31))
import run_v31 as prior
from quota_scope import CPU_QUOTA, SOURCE, quota_finding
from run_pairs import load, require, save, sha

r = prior.r
core = r.core
common = prior.common
NATIVE = PAIRED / "results/boutique_admission_19/full"
MIXED = common.STUDY / "v2.10通用预算/results/live-default20x30-20261201/boutique_admission_17/trace.json"
CASE = "boutique/admission/19"


class QuotaAwareASRS(r.GoalAwareASRS):
    def __init__(self, *args, settings, review_model):
        super().__init__(*args, settings=settings, review_model=review_model)
        baseline = self.base_scope
        self.base_scope = lambda ledger, candidate: quota_finding(ledger, candidate) or baseline(ledger, candidate)


def ledger_from(steps, namespace):
    ledger = core.EvidenceLedger(namespace)
    for row in steps:
        if row["action_type"] != "tool":
            continue
        value = {f.name: row[f.name] for f in fields(core.StepRecord) if f.name in row}
        ledger.append(core.StepRecord(**({"prompt": "", "raw_model_output": ""} | value)))
    return ledger


def inputs():
    paths = (Path(__file__), HERE / "quota_scope.py", HERE / "预实验协议.md",
             SOURCE / "creation_failure.py", SOURCE / "predicates.py", SOURCE / "fact_comparison.py",
             NATIVE / "trace.json", NATIVE / "reviews.json", NATIVE / "model.jsonl", MIXED)
    return prior.files() | {str(p): sha(p.read_bytes()) for p in paths}


def screen(folder):
    rows = {}
    for key, body in load(folder / "tool_cache.json").items():
        if key.startswith("DescribeResource:") and isinstance(body, str):
            args = json.loads(key.partition(":")[2])
            if args.get("namespace") == "boutique" and args.get("resource_type") in ("deployment", "deployments", "replicaset", "replicasets"):
                rows[(args["resource_type"].removesuffix("s"), args["name"])] = (args, body)
    deployments = [(name, args, raw) for (kind, name), (args, raw) in rows.items()
                   if kind == "deployment" and "ReplicaFailure" in raw and "FailedCreate" in raw]
    if len(deployments) != 1:
        return None
    deploy, _, d = deployments[0]
    latest = next((line.partition(":")[2].strip().split() for line in d.splitlines() if line.startswith("NewReplicaSet:")), [])
    if not latest or ("replicaset", latest[0]) not in rows:
        return None
    rep_args, rep_raw = rows["replicaset", latest[0]]
    failures = [line.casefold() for line in rep_raw.splitlines() if re.match(r"\s*Warning\s+FailedCreate\b", line)]
    if failures and all(all(token in line for token in ("exceeded quota", "requested:", "used:", "limited:", "cpu="))
                        for line in failures):
        group = "quota_record"
    elif any("service account" in line and "looking up" in line for line in failures):
        group = "other_creation_blocker"
    else:
        return None
    return {"group": group, "workload": deploy, "replicaset": latest[0]}


def prepare():
    used = core.prior.previously_exposed()
    eligible = {"quota_record": [], "other_creation_blocker": []}
    archived_quota = []
    for folder in (core.SOURCE / "benchmark/boutique/admission").iterdir():
        case = f"boutique/admission/{folder.name}"
        if (not folder.name.isdecimal()
                or not all((folder / f).is_file() for f in ("tool_cache.json", "metadata.json", "raw_data/logs.json"))):
            continue
        if selected := screen(folder):
            if case not in used:
                eligible[selected["group"]].append({"case": case, **selected, "exposure": "unused"})
            elif selected["group"] == "quota_record" and case != CASE:
                archived_quota.append({"case": case, **selected, "exposure": "development_archive"})
    jobs = []
    for group, choices in eligible.items():
        available = choices or (archived_quota if group == "quota_record" else [])
        require(available, f"No usable observation in {group}")
        jobs.append(min(available, key=lambda row: sha(f"{SEED}:{row['case']}".encode())))
    OUT.mkdir(exist_ok=False)
    save(OUT / "plan.json", {"seed": SEED, "files": inputs(), "new_cases": jobs, "excluded": sorted(used),
                             "eligible_counts": {k: len(v) for k, v in eligible.items()}, "archive_quota_options": len(archived_quota),
                             "snapshots": common.snapshot_files(core.SOURCE, jobs), "new_model_calls": 0})
    print(json.dumps({"jobs": jobs, "pools": {k: len(v) for k, v in eligible.items()}}), flush=True)


def checked():
    plan = load(OUT / "plan.json")
    require(plan["files"] == inputs() and plan["seed"] == SEED and
            plan["snapshots"] == common.snapshot_files(core.SOURCE, plan["new_cases"]), "Frozen experiment changed")
    return plan


def replay(hook, goal):
    trace = load(NATIVE / "trace.json")
    recorded, = load(NATIVE / "reviews.json")
    checkpoint = recorded["round"]
    actual = common.journal(NATIVE / "model.jsonl")[recorded["review_attempts"][0]["model_call"]-1]
    ledger = ledger_from([row for row in trace["steps"] if row["step_id"] < checkpoint], "boutique")
    snapshot = core.Snapshot(core.SOURCE, CASE)
    review = SimpleNamespace(records=[])

    def generate(prompt):
        require(sha(prompt.encode()) == actual["prompt_sha256"] and not review.records, "Original review prompt differed")
        review.records.append(actual)
        return {"text": actual["text"]}

    review.generate = generate
    state = core.CaseState("case", "boutique", trace["question"], metadata=trace["metadata"],
                           max_steps=30, current_step=checkpoint-1)
    tool_view = SimpleNamespace(calls=len(ledger.entries), remaining=20-len(ledger.entries), rejected={}, reused={})
    agent = SimpleNamespace(remaining=30-actual["round"], model=review)
    asrs = hook(ledger, tool_view, agent, snapshot.registry, core.render_tools_description(snapshot.registry),
                settings=r.Settings(goal=goal), review_model=review)
    draft = recorded["draft"]
    step = core.StepRecord(checkpoint, "", "", action_type="submit", action_name="Submit", action_input=draft,
                           final_answer=json.dumps(draft))
    result = asrs.after_action(state, step)
    event, = asrs.events
    require(len(review.records) == 1 and (result.action_type == "submit") == (event["decision"] == "accept"),
            "The archived review decision changed protocol")
    return {"decision": event["decision"], "scope": event.get("scope_finding"),
            "verified_snapshot": event.get("verified_snapshot"), "final": json.loads(result.final_answer) if result.final_answer else None}


def execute():
    plan = checked()
    off = replay(r.GoalAwareASRS, r.SNAPSHOT_GOAL)
    on = replay(QuotaAwareASRS, r.SNAPSHOT_GOAL)
    report = replay(QuotaAwareASRS, r.INCIDENT_GOAL)
    require(off["decision"] == "abstain" and on["decision"] == "accept"
            and report["decision"] == "abstain" and report["verified_snapshot"], "The replay scope was not preserved")
    nominal = {"root_cause": CPU_QUOTA, "fault_object": "namespace/boutique"}
    mixed_trace = load(MIXED)
    mixed = asdict(quota_finding(ledger_from(mixed_trace["steps"], mixed_trace["metadata"]["namespace"]), nominal))
    require(mixed["status"] != "supported", "Historical competing reasons accepted")

    new = []
    for job in plan["new_cases"]:
        snapshot = core.Snapshot(core.SOURCE, job["case"])
        steps = []
        for kind in ("deployment", "replicaset"):
            name = job["workload"] if kind == "deployment" else job["replicaset"]
            args = {"resource_type": kind, "name": name, "namespace": snapshot.namespace}
            raw = snapshot.executor.execute("DescribeResource", args)
            steps.append({"step_id": len(steps)+1, "action_type": "tool", "action_name": "DescribeResource",
                          "action_input": args, "error": raw.get("error"), "observation": raw.get("observation")})
        save(OUT / (job["case"].replace("/", "_") + "-observations.json"), steps)
        ledger = ledger_from(steps, snapshot.namespace)
        finding = asdict(quota_finding(ledger, nominal))
        row = job | {"finding": finding, "observations": steps, "new_tools": len(steps)}
        save(OUT / (job["case"].replace("/", "_") + ".json"), row)
        new.append(row)
    label = load(core.SOURCE / "benchmark" / CASE / "metadata.json")["result"]
    score = common.prediction_scores(on["final"]["top_3_predictions"], label)
    save(OUT / "summary.json", {"historical_pair": {"off": off, "on": on, "reported": report, "on_score": score},
                               "mixed_real_rejection": mixed, "new_observations": new,
                               "new_tools": sum(row["new_tools"] for row in new), "new_models": 0})
    print(json.dumps({"replay": [off["decision"], on["decision"], report["decision"]],
                      "mixed": mixed["status"], "new": [x["finding"]["status"] for x in new]}), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("phase", choices=("prepare", "execute"))
    {"prepare": prepare, "execute": execute}[p.parse_args().phase]()
