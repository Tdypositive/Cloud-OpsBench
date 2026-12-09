"""Freeze, execute, and score v3.1 runs or verify an independent request capture."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import re
import sys

import runtime_v31 as r
from run_pairs import client, load, require, save, sha

HERE = Path(__file__).resolve().parent
OUT = HERE / "results"
INCIDENT = HERE.parent / "真实请求地址归因预实验"
sys.path.insert(0, str(INCIDENT))
from loopback_requests import bindings
from verify_requests import qualify, qualify_observed_chain

core = r.core
common = core.prior.common


def files():
    paths = (Path(__file__), Path(r.__file__), HERE / "验收协议.md",
             HERE.parent / "快照与报障分层停止预实验/layered_address_stop.py",
             HERE.parent / "具名服务发现在线预实验/named_service_scope.py",
             HERE.parent / "地址补查在线接入预实验/address_online.py",
             HERE.parent / "具名Pod地址补查预实验/pod_address_followup.py",
             HERE.parent / "服务取证掉队复盘预实验/service_evidence.py",
             HERE.parent / "短理由复核预实验/short_reason_review.py",
             HERE.parent / "精简复核对照预实验/compact_review.py",
             INCIDENT / "verify_requests.py", INCIDENT / "loopback_requests.py",
             common.STUDY / "研究方案v3.1_统一版.md")
    return core.prior.files() | {str(path): sha(path.read_bytes()) for path in paths}


def prepare(args, target):
    require(args.case and re.fullmatch(r"boutique/[a-z_]+/\d+", args.case), "Expected one Boutique case")
    require((core.SOURCE / "benchmark" / args.case / "metadata.json").is_file(), "Missing case")
    settings = r.Settings(acquisition=args.acquisition, stopping=args.stopping, goal=args.goal, uncovered=args.uncovered,
                          review_format=args.review_format, tools=args.tools, models=args.models,
                          diagnostic_tokens=args.diagnostic_tokens, review_tokens=args.review_tokens)
    target.mkdir(parents=True, exist_ok=False)
    save(target / "plan.json", {"proposal": "v3.1", "phase": "development_pilot", "case": args.case,
                                "settings": asdict(settings), "files": files(),
                                "snapshots": common.snapshot_files(core.SOURCE, [{"case": args.case}]),
                                "model": {k: common.SETTINGS[k] for k in ("model", "temperature", "thinking", "auto_retries")}})
    print(json.dumps({"case": args.case, "settings": asdict(settings)}), flush=True)


def online(target):
    plan = load(target / "plan.json")
    require(plan["files"] == files() and plan["snapshots"] == common.snapshot_files(core.SOURCE, [{"case": plan["case"]}]),
            "Frozen run changed")
    settings = r.Settings(**plan["settings"])
    with client() as sdk:
        actual = r.dispatch(plan["case"], target / "live", settings, sdk)
    record = {"runtime": actual, "verification": actual["verification"]}
    if settings.goal == r.SNAPSHOT_GOAL:
        truth = load(core.SOURCE / "benchmark" / plan["case"] / "metadata.json")["result"]
        record["official_snapshot_score"] = common.prediction_scores(actual["predictions"], truth)
    save(target / "scored.json", record)
    print(json.dumps(record, ensure_ascii=False), flush=True)


def verify_request(path, platform, target):
    require(path is not None and path.is_file(), "Expected an independent request capture")
    raw = load(path)
    if platform == "loopback":
        result = qualify_observed_chain(raw, bindings(raw["before"]), bindings(raw["after"]))
    else:
        result = qualify(raw)
    target.mkdir(parents=True, exist_ok=False)
    save(target / "request.json", {"capture": str(path.resolve()), "capture_sha256": sha(path.read_bytes()),
                                  "platform": platform, "observation": result,
                                  "verifier_sha256": sha((INCIDENT / "verify_requests.py").read_bytes())})
    print(json.dumps({k: result[k] for k in ("snapshot", "incident")}), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("phase", choices=("prepare", "online", "verify-request"))
    p.add_argument("--run", required=True)
    p.add_argument("--case")
    p.add_argument("--acquisition", choices=core.ACQUISITION, default="cdea")
    p.add_argument("--stopping", choices=core.STOPPING, default="asrs")
    p.add_argument("--goal", choices=(r.SNAPSHOT_GOAL, r.INCIDENT_GOAL), default=r.SNAPSHOT_GOAL)
    p.add_argument("--uncovered", choices=("hold", "model_only"), default="hold")
    p.add_argument("--review-format", choices=("original", "short_reason"), default="original")
    p.add_argument("--tools", type=int, default=20)
    p.add_argument("--models", type=int, default=30)
    p.add_argument("--diagnostic-tokens", type=int, default=550)
    p.add_argument("--review-tokens", type=int, default=550)
    p.add_argument("--input", type=Path)
    p.add_argument("--platform", choices=("loopback", "kubernetes"), default="loopback")
    args = p.parse_args()
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.run), "Use a simple unique run name")
    folder = OUT / args.run
    if args.phase == "prepare":
        prepare(args, folder)
    elif args.phase == "online":
        online(folder)
    else:
        verify_request(args.input, args.platform, folder)
