"""Run the r7 scope policy through the shared Agent dispatcher."""

from argparse import ArgumentParser
from dataclasses import asdict
from functools import partial
from pathlib import Path
import re

import component_availability as component
import run_workload_inventory as r6
from run_pairs import client, load, require, save, sha


def main():
    parser = ArgumentParser()
    parser.add_argument("--case", required=True, help="A Boutique snapshot ID, e.g. boutique/group/123")
    parser.add_argument("--run", required=True, help="A new local run directory name")
    parser.add_argument("--component-rule", choices=("on", "off"), default="on")
    parser.add_argument("--goal", choices=(r6.r.SNAPSHOT_GOAL, r6.r.INCIDENT_GOAL), default=r6.r.SNAPSHOT_GOAL)
    parser.add_argument("--tools", type=int, default=20)
    parser.add_argument("--models", type=int, default=30)
    args = parser.parse_args()
    require(re.fullmatch(r"boutique/[a-z_]+/\d+", args.case) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.run),
            "Invalid snapshot ID or run name")
    source, common = r6.core.SOURCE, r6.common
    metadata = source / "benchmark" / args.case / "metadata.json"
    require(metadata.is_file(), "Missing snapshot")
    settings = r6.r.Settings(goal=args.goal, tools=args.tools, models=args.models)
    rules = component.load_rules() if args.component_rule == "on" else {}
    paths = (Path(__file__), Path(component.__file__), component.POLICY, component.KNOWLEDGE)
    files = r6.frozen_files() | {str(path): sha(path.read_bytes()) for path in paths}
    folder = Path(__file__).resolve().parent / "results" / args.run
    output = folder / "live"
    folder.mkdir(parents=True, exist_ok=False)
    save(folder / "plan.json", {"proposal": "v3.1", "runtime_revision": "v3.1-r7", "case": args.case,
         "component_rule": args.component_rule, "files": files, "settings": asdict(settings), "model": common.SETTINGS,
         "snapshots": common.snapshot_files(source, [{"case": args.case}])})
    hooks = partial(component.ComponentASRS, component_rules=rules, controller_route=True, template_route=True,
                    workload_route=True)
    with client() as sdk:
        result = r6.kernel.dispatch(args.case, output, settings, sdk, hooks, r6.route.QuotaContext)
    if args.goal == r6.r.SNAPSHOT_GOAL:
        save(folder / "official_score.json", common.prediction_scores(result["predictions"], load(metadata)["result"]))


if __name__ == "__main__":
    main()
