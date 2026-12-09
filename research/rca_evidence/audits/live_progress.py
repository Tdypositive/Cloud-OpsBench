"""Display only numerical progress and validated run identifiers in CI."""
import argparse
import json
import re
import time
from pathlib import Path

ARMS = {"native_baseline", "native_cdea", "native_asrs", "native_cdea_asrs"}
EVENTS = {"started", "completed", "worker_failed", "arm_validation_failed", "provider_halt"}
STATUSES = {"accept", "abstain", "max_steps", "run_failure", "format_incomplete", "max_tools", "timeout"}


def rows(path):
    if not path.is_file():
        return
    with path.open("rb") as handle:
        for line in handle:
            if not line.endswith(b"\n"):
                break
            try:
                row = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if isinstance(row, dict):
                yield row


def number(value):
    return value if type(value) is int and value >= 0 else None


def snapshot(plan, runs):
    pairs = [(i["case"], a) for i in plan["assignments"] for a in i["arms"]]
    if not pairs or len(set(pairs)) != len(pairs) or not all(
        re.fullmatch(r"boutique/[a-z_]+/[0-9]+", c) and a in ARMS for c, a in pairs
    ):
        raise ValueError("Invalid planned assignments")
    events = []
    active = None
    complete = set()
    for row in rows(runs / "execution_events.jsonl"):
        pair = (row.get("case"), row.get("arm"))
        event = row.get("event")
        if pair not in pairs or event not in EVENTS:
            continue
        if event == "started":
            active = pair
        elif event == "completed":
            complete.add(pair)
        if event != "started" and active == pair:
            active = None
        item = {"event": event, "case": pair[0], "arm": pair[1],
                "run_index": pairs.index(pair) + 1, "completed_runs": len(complete),
                "planned_runs": len(pairs)}
        if event == "completed":
            item.update(status=row["status"] if row.get("status") in STATUSES else "other",
                        model_calls=number(row.get("model_calls")), tools=number(row.get("tools")))
        events.append(item)
    heartbeat = {"event": "heartbeat", "completed_runs": len(complete), "planned_runs": len(pairs)}
    if active is not None:
        count = known = missing = 0
        for row in rows(runs / active[0] / active[1] / "model.jsonl"):
            if number(row.get("round")) != count + 1:
                continue
            count += 1
            usage = row.get("usage")
            usage = usage if isinstance(usage, dict) else {}
            a, b = (number(usage.get(k)) for k in ("prompt_tokens", "completion_tokens"))
            if a is None or b is None:
                missing += 1
            else:
                known += a + b
        heartbeat.update(case=active[0], arm=active[1], run_index=pairs.index(active)+1,
                         recorded_model_requests=count, known_tokens=known,
                         usage_missing_requests=missing)
    return events, heartbeat


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--runs", type=Path, required=True)
    p.add_argument("--cursor", type=Path, required=True)
    a = p.parse_args()
    events, heartbeat = snapshot(json.loads(a.plan.read_text()), a.runs)
    cursor = int(a.cursor.read_text()) if a.cursor.is_file() else 0
    for item in events[cursor:]:
        print(json.dumps(item, sort_keys=True), flush=True)
    a.cursor.write_text(str(len(events)))
    print(json.dumps(heartbeat, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
