"""Preserve the initial online pilot and repeat its two cases with directional request scope."""

from argparse import ArgumentParser
import json
from pathlib import Path
from unittest.mock import patch

import incident_quota_directional as revised
import run_quota_incident_pilot as original
from run_pairs import client, load, require, save, sha


HERE = Path(__file__).resolve().parent
OUT = HERE / "results" / "quota-incident-directional-20261207"
ORIGINAL = original.OUT


def sources():
    files = (Path(__file__), Path(revised.__file__), HERE / "修正复测协议.md", ORIGINAL / "summary.json")
    return {str(path): sha(path.read_bytes()) for path in files}


def prepare():
    prior, bundles = original.checked()
    OUT.mkdir(parents=True, exist_ok=False)
    save(OUT / "plan.json", prior | {"correction_files": sources(), "reference_run": str(ORIGINAL)})
    save(OUT / "tool_views.json", bundles)


def checked():
    with patch.object(original, "OUT", OUT):
        plan, bundles = original.checked()
    require(plan["correction_files"] == sources(), "Correction path changed after preflight")
    return plan, bundles


def online():
    plan, bundles = checked()
    with (client() as sdk, patch.object(original, "OUT", OUT),
          patch.object(original.policy, "IncidentQuotaASRS", revised.DirectionalQuotaASRS)):
        for case in plan["cases"]:
            result = original.dispatch(case, bundles[case], original.r.Settings(**plan["settings"]), sdk)
            print(json.dumps({"case": case, "status": result["status"], "tools": result["tools"],
                              "models": result["model_calls"]}), flush=True)


def score():
    checked()
    with patch.object(original, "OUT", OUT):
        original.score()


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "online", "score"))
    {"prepare": prepare, "online": online, "score": score}[parser.parse_args().phase]()
