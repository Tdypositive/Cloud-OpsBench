"""Read two sealed response actions without dispatching or exporting text."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import subprocess
import sys

from native_baseline import native_module
from native_main_experiment import ROOT
import route_paid_readback as archive

ACTION_TYPES = frozenset("""
GetAlerts GetResources DescribeResource GetClusterConfiguration GetAppYAML
GetErrorLogs GetRecentLogs GetServiceDependencies CheckNodeServiceStatus
CheckServiceConnectivity ListCodeFiles GetSourceCode SelectSymptom Submit
""".split())
ARMS = {"control", "handoff"}
BLIND_IDS = {"blind_17", "blind_80"}


def main():
    sealed, map_dir, original = map(Path, sys.argv[1:])
    secret = os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE", "")
    assert len(secret) >= 16 and not set(secret) & {"\n", "\r"}
    assert {p.stem for p in sealed.glob("blind_*.gpg")} == BLIND_IDS
    with TemporaryDirectory() as home:
        home = Path(home)
        def read_gpg(path):
            assert path.is_file() and path.stat().st_size < 2**20
            result = subprocess.run(["gpg", "--homedir", str(home), "--batch", "--no-tty",
                "--pinentry-mode", "loopback", "--passphrase-fd", "0", "--decrypt", str(path)],
                input=(secret+"\n").encode(), capture_output=True, check=True, timeout=40)
            return json.loads(result.stdout)

        archive.SEALED_SHA = "94dad6bc4f81202fd96f3c23dfcc26b28dc6a1ab7d8c047484752070ad90bdbf"
        (home/"original").mkdir(mode=0o700)
        prior = archive.unpack(original, home/"original", secret)
        plan = archive.read(prior/"plan.json")
        assert plan["plan_id"] == "249fa654cb4ead07b9f3686c912f02cf995052cca7ed3f19e16f86bb45adda64"
        trace = archive.read(prior/"boutique/performance/24/native_cdea/trace.json")["steps"]
        assert len(trace) == 24
        def scope(tool, args):
            keys = {"GetRecentLogs": ("namespace", "service_name"), "ListCodeFiles": ("app_name",)}.get(tool)
            if keys and isinstance(args, dict) and all(isinstance(args.get(k), str) and args[k] for k in keys):
                return tuple(args[k] for k in keys)
            return None
        parser = native_module(ROOT).OutputParser()
        result = {}
        for blind_id in sorted(BLIND_IDS):
            reply = read_gpg(sealed / (blind_id + ".gpg"))
            assert set(reply) == {"content", "finish_reason"}
            assert isinstance(reply["content"], str)
            parsed = parser.parse(reply["content"])
            action = parsed.get("action_name")
            info = parsed.get("action_input")
            result[blind_id] = {
                "parseable": parsed.get("type") == "tool" and reply["finish_reason"] == "stop",
                "action": action if action in ACTION_TYPES else "not_allowlisted",
                "has_parameters": isinstance(info, dict) and bool(info),
                "same_effective_scope_turns": [
                    i for i, old in enumerate(trace[:7], 1)
                    if old["action_type"] == "tool" and old["action_name"] == action
                    and scope(action, info) is not None
                    and scope(action, info) == scope(action, old["action_input"])
                ],
                "exact_arguments_turns": [
                    i for i, old in enumerate(trace[:7], 1)
                    if old["action_type"] == "tool" and old["action_name"] == action
                    and isinstance(info, dict) and old["action_input"] == info
                ],
            }
        identities = read_gpg(map_dir/"unmask-separately.gpg")
        assert set(identities) == ARMS and set(identities.values()) == BLIND_IDS
        unmasked = {arm: result[blind] for arm,blind in identities.items()}
        assert unmasked["control"]["action"] == "ListCodeFiles"
        print("VERIFIED_ACTION_TYPES " + json.dumps({
            "source_run": 49151367704, "rows": unmasked, "provider_calls": 0,
            "returned_actions_executed": 0, "semantic_review": "not_scored"
        }, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        origin = [(Path(f.filename).name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
        sys.exit(json.dumps({"class": type(exc).__name__, "origin": origin}))
