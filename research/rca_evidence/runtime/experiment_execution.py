"""Append-only execution accounting; no provider network calls in this module."""
import json
from pathlib import Path


def model_accounting(path):
    if not path.is_file():
        return {"journal_available": False, "requests": None, "input_tokens": None,
                "output_tokens": None, "total_tokens": None, "usage_missing_requests": None,
                "status_counts": {}, "provider_stop": None, "response_models": []}
    from collections import Counter
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if [r.get("round") for r in rows] != list(range(1, len(rows)+1)):
        raise ValueError("Noncontiguous model request journal")
    usages = [r.get("usage") or {} for r in rows]
    known = [u for u in usages if all(type(u.get(k)) is int and u[k] >= 0
                                       for k in ("prompt_tokens", "completion_tokens"))]
    missing = len(rows) - len(known)
    provider_stop = next((r["http_status"] for r in rows if r.get("status") == "api_rejected"
                         and r.get("http_status") in {400, 401, 403, 404, 429}), None)
    return {"journal_available": True, "requests": len(rows),
            "input_tokens": sum(u["prompt_tokens"] for u in known) if not missing else None,
            "output_tokens": sum(u["completion_tokens"] for u in known) if not missing else None,
            "total_tokens": sum(u["prompt_tokens"]+u["completion_tokens"] for u in known) if not missing else None,
            "known_input_tokens": sum(u["prompt_tokens"] for u in known),
            "known_output_tokens": sum(u["completion_tokens"] for u in known),
            "usage_missing_requests": missing,
            "status_counts": dict(Counter(r.get("status", "unrecorded") for r in rows)),
            "provider_stop": provider_stop,
            "response_models": sorted({r["model"] for r in rows if isinstance(r.get("model"), str)})}


def append_event(output, row):
    with (output / "execution_events.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def started_pairs(output):
    path = output / "execution_events.jsonl"
    if not path.is_file():
        return set()
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {(row["case"], row["arm"]) for row in rows if row.get("event") == "started"}


def session_error_path(output):
    for index in range(1, 10000):
        path = output / ("run_errors.json" if index == 1 else f"run_errors_session_{index:04d}.json")
        if not path.exists():
            return path
    raise ValueError("Too many execution sessions")


def resume_boundary(output, plan, *, resume):
    """Never silently reissue an attempted arm, even if no result was saved."""
    if resume:
        frozen = output / "plan.json"
        if not frozen.is_file() or json.loads(frozen.read_text(encoding="utf-8")) != plan:
            raise ValueError("Resume requires the exact original plan")
        return started_pairs(output)
    output.mkdir(parents=True, exist_ok=False)
    with (output / "plan.json").open("x", encoding="utf-8") as handle:
        json.dump(plan, handle, ensure_ascii=False, indent=2, sort_keys=True)
    return set()


def bind_endpoint(output, endpoint, *, resume):
    """Freeze the exact approved endpoint without recording credentials or URL.

    A fingerprint identifies configuration, not the provider's model weights.
    It does not authenticate the provider or guarantee identical model revisions.
    """
    from hashlib import sha256
    identity = {"schema":1, "endpoint_sha256":sha256(endpoint.rstrip("/").encode()).hexdigest()}
    path = output / "provider_binding.json"
    if resume:
        if not path.is_file() or json.loads(path.read_text(encoding="utf-8")) != identity:
            raise ValueError("Resume requires the original recorded model endpoint")
    else:
        with path.open("x", encoding="utf-8") as handle:
            json.dump(identity, handle, sort_keys=True)
