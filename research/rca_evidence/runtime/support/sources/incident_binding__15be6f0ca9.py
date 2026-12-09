"""Bind a claimed application failure to an explicit, timed public report."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re

from grounding import object_token


LOG_TOOLS = ("GetRecentLogs", "GetErrorLogs")
REPORT_FIELDS = {"reference", "target", "namespace", "request_id", "window_start", "window_end"}
TIMESTAMP = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})")


@dataclass(frozen=True, order=True)
class Instant:
    second: datetime
    nanos: int

    def isoformat(self):
        base = self.second.isoformat()
        if not self.nanos:
            return base
        fraction = f"{self.nanos:09d}".rstrip("0")
        return f"{base[:-6]}.{fraction}{base[-6:]}"


def instant(value):
    match = TIMESTAMP.fullmatch(value) if isinstance(value, str) else None
    if not match:
        return None
    try:
        base = datetime.fromisoformat(match[1] + match[3].replace("Z", "+00:00")).astimezone(timezone.utc)
        nanos = int((match[2] or "0").ljust(9, "0"))
        return Instant(base, nanos)
    except (ValueError, OverflowError):
        return None


def validate_report(report, namespace, allowed_targets):
    if report is None:
        return None
    if not isinstance(report, dict) or set(report) != REPORT_FIELDS:
        raise ValueError("Incident context must contain only the six public report fields")
    if not all(isinstance(value, str) and value.strip() for value in report.values()):
        raise ValueError("Incident context fields must be nonempty strings")
    if report["namespace"] != namespace:
        raise ValueError("Incident namespace differs from the diagnostic namespace")
    kind, separator, name = report["target"].partition("/")
    if kind != "app" or not separator or name not in allowed_targets.get("app", ()):
        raise ValueError("This incident binding route requires an allowed named application")
    start, end = instant(report["window_start"]), instant(report["window_end"])
    if not start or not end or start > end:
        raise ValueError("Incident times must be ordered ISO-8601 timestamps with explicit offsets")
    return dict(report)


def events(text):
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        return ()
    if isinstance(payload, dict):
        payload = payload.get("events", [payload])
    return [event for event in payload if isinstance(event, dict)] if isinstance(payload, list) else ()


def is_failed(event):
    status = event.get("http_status")
    return event.get("outcome") in ("failed", "error") or type(status) is int and 400 <= status <= 599


def reported_binding(h, records, report):
    if not report:
        return {"status": "report_context_unavailable"}
    if h.target != report["target"]:
        return {"status": "reported_target_mismatch"}
    if not h.scope_verified or h.mechanism + ".link" not in h.predicates:
        return {"status": "local_event_link_unverified"}
    scope_refs = {citation["observation_id"] for citation in h.scope_citations}
    question = records.get("question")
    if not question:
        return {"status": "diagnostic_snapshot_unverified"}
    start, end = instant(report["window_start"]), instant(report["window_end"])
    request = report["request_id"]
    app = report["target"].split("/", 1)[1]
    verified = {}
    for entry in h.facts.get("event_link", ()):
        fact = entry["fact"]
        claimed = fact["identity"]
        claimed_time = instant(fact["time_scope"])
        if (claimed["incident"] != report["reference"] or claimed["object"] not in (h.target, app)
                or not claimed_time or not start <= claimed_time <= end):
            continue
        for citation in entry["citations"]:
            ref, quote = citation["observation_id"], citation["quote"]
            record = records.get(ref)
            if (ref not in scope_refs or not record or record.status != "recorded"
                    or record.snapshot_id != question.snapshot_id or record.tool not in LOG_TOOLS
                    or record.arguments.get("namespace") != report["namespace"]
                    or record.arguments.get("service_name") != app):
                continue
            for event in events(record.text):
                time = event.get("timestamp")
                event_id = event.get("event_id")
                if (event.get("target") != h.target or event.get("namespace") != report["namespace"]
                        or event.get("request_id") != request or event_id != claimed["event"]
                        or not is_failed(event) or not isinstance(time, str) or instant(time) != claimed_time
                        or not object_token(request, quote) or not object_token(event_id, quote) or time not in quote):
                    continue
                key = event_id, claimed_time
                verified.setdefault(key, set()).add(ref)
    if len(verified) != 1:
        return {"status": "reported_event_ambiguous" if verified else "reported_event_unverified"}
    (event, timestamp), refs = next(iter(verified.items()))
    return {"status": "verified_reported_event", "reference": report["reference"], "target": h.target,
            "request_id": request, "event_id": event, "timestamp": timestamp.isoformat(), "observation_ids": sorted(refs)}
