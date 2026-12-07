"""Replay archived Qwen responses through both packaged entry points without an API key."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from adapters import DUAL, REPO, STUDY, engine
from asrs import snapshot_hooks
from ledger import restore, sha
from run_agent import dispatch_incident


SNAPSHOT = f"{STUDY}/{DUAL}/v3.1工作负载清单在线验收/results/workload-inventory-live-20261207-r2/live/model.jsonl"
INCIDENT = f"{STUDY}/{DUAL}/v3.1配额报障在线验收/results/quota-incident-directional-20261207"


def replay(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    consumed = []

    def completion(**kwargs):
        row = rows[len(consumed)]
        if row["prompt_sha256"] != sha(kwargs["messages"][0]["content"].encode()):
            raise ValueError(f"Archived prompt differs at request {len(consumed) + 1}")
        consumed.append(row)
        usage = None if row["usage"] is None else SimpleNamespace(model_dump=lambda **_kwargs: row["usage"])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=row["text"]),
                                                        finish_reason=row["finish_reason"])],
                               usage=usage, model=row["model"], id=row["response_id"])

    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion))), consumed, len(rows)


def main(data_root):
    with TemporaryDirectory(prefix="rca-v31-smoke-") as directory, engine(data_root) as runtime:
        path = Path(directory)
        restore(path, prefixes=(SNAPSHOT, INCIDENT + "/r01/model.jsonl", INCIDENT + "/tool_views.json"))
        import quota_online
        r = runtime.kernel.r
        sdk, consumed, expected = replay(path / SNAPSHOT)
        snap = runtime.kernel.dispatch("boutique/admission/41", path / "snapshot", r.Settings(), sdk, snapshot_hooks(runtime), quota_online.QuotaContext)
        if len(consumed) != expected or snap["status"] != "accept" or snap["predictions"][0]["root_cause"] != "namespace_pod_quota_exceeded":
            raise ValueError(f"Snapshot contract failed: {len(consumed)}/{expected} archived responses and {snap['status']}")
        inputs = json.loads((path / INCIDENT / "tool_views.json").read_text(encoding="utf-8"))["r01"]
        sdk, consumed, expected = replay(path / INCIDENT / "r01/model.jsonl")
        result = dispatch_incident(runtime, inputs, path / "incident", r.Settings(goal=r.INCIDENT_GOAL), sdk)
        if len(consumed) != expected or result["status"] != "accept" or result["predictions"][0]["root_cause"] != "namespace_pod_quota_exceeded":
            raise ValueError(f"Incident contract failed: {len(consumed)}/{expected} archived responses and {result['status']}")
        print(json.dumps({"snapshot": {"status": snap["status"], "archived_responses": snap["model_calls"]},
                          "incident": {"status": result["status"], "archived_responses": result["model_calls"]},
                          "live_model_requests": 0}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-root", type=Path, default=REPO)
    main(parser.parse_args().data_root)
