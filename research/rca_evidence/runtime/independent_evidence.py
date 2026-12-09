"""Persist actual ledger observations and prepare strategy-blind review packets.

No benchmark labels, model prompts, validator conclusions, or hypothetical
unexecuted cache reads enter review packets. Raw observations remain private
research artifacts and may contain application configuration.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import random

from experiment_utils import arm_path, read, write


def capturing_hook(factory):
    captured = []
    def create(*args, **kwargs):
        hook = factory(*args, **kwargs)
        captured.append(hook)
        return hook
    return create, captured


def observation_rows(ledger):
    rows = []
    for entry, step in zip(ledger.entries, ledger.steps, strict=True):
        raw = step.observation or ""
        if sha256(raw.encode()).hexdigest() != entry["observation_sha256"]:
            raise ValueError("Observation bytes do not match ledger receipt")
        rows.append({"step": entry["step"], "tool": entry["tool"], "arguments": entry["args"],
                     "status": entry["status"], "error": entry["error"], "observation": raw,
                     "observation_sha256": entry["observation_sha256"]})
    if len({row["step"] for row in rows}) != len(rows):
        raise ValueError("Duplicate evidence step")
    return rows


def save_observations(destination, captured):
    if len(captured) != 1:
        raise ValueError("Expected one actual hook per dispatched case")
    ledger = captured[0].ledger
    if read(destination / "ledger.json") != ledger.entries:
        raise ValueError("Exported observations differ from persisted ledger")
    write(destination / "observations.json", observation_rows(ledger))


def latest_draft(trace, events):
    for event in reversed(events):
        if isinstance(event.get("draft"), dict) and event["draft"].get("top_3_predictions"):
            return event["draft"]
    for step in reversed(trace.get("steps", [])):
        if step.get("action_name") == "Submit" and isinstance(step.get("action_input"), dict):
            if step["action_input"].get("top_3_predictions"):
                return step["action_input"]
    return None


def review_packet(path, result):
    trace = read(path / "trace.json")
    events = read(path / "reviews.json")
    ledger = read(path / "ledger.json")
    if not (path / "observations.json").is_file():
        return None, "raw_observation_export_missing"
    observations = read(path / "observations.json")
    if len(observations) != len(ledger):
        raise ValueError("Missing ledger observation")
    for row, entry in zip(observations, ledger, strict=True):
        if (row["step"] != entry["step"] or row["tool"] != entry["tool"]
                or row["arguments"] != entry["args"] or row["status"] != entry["status"]
                or row["error"] != entry["error"]
                or sha256(row["observation"].encode()).hexdigest() != entry["observation_sha256"]
                or row["observation_sha256"] != entry["observation_sha256"]):
            raise ValueError("Observation export provenance mismatch")
    if result["status"] == "accept":
        predictions = result["predictions"]
    else:
        draft = latest_draft(trace, events)
        predictions = (draft or {}).get("top_3_predictions", [])
    if not predictions:
        return None, "no_candidate_to_review"
    lead = predictions[0]
    # Remove original step numbers and model reasoning, not observation text.
    packet = {"reported_symptom": trace.get("question"),
              "candidate": {k: lead[k] for k in ("fault_object", "root_cause")},
              "observations": [{"ref": f"O{i:03d}", **{k: row[k] for k in
                                ("tool", "arguments", "status", "error", "observation")}}
                               for i, row in enumerate(observations, 1)]}
    return packet, None


def export(output, destination, seed=20261208):
    plan = read(output / "plan.json")
    rows, missing = [], []
    for item in plan["assignments"]:
        for arm in item["arms"]:
            case = item["case"]
            path = arm_path(output, case, arm)
            if not (path / "result.json").is_file():
                missing.append({"case": case, "arm": arm, "reason": "missing_run"})
                continue
            result = read(path / "result.json")
            packet, reason = review_packet(path, result)
            if packet is None:
                missing.append({"case": case, "arm": arm, "reason": reason})
                continue
            rows.append((packet, {"case": case, "arm": arm, "status": result["status"]}))
    random.Random(seed).shuffle(rows)
    blinded, mapping = [], []
    for index, (packet, identity) in enumerate(rows, 1):
        review_id = f"R{index:05d}"
        blinded.append({"review_id": review_id, **packet})
        mapping.append({"review_id": review_id, **identity})
    destination.mkdir(parents=True, exist_ok=False)
    write(destination / "review_packets.json", {"scope": "snapshot_local_evidence_independent_review",
          "rubric": {"B": "object and scope binding", "M": "mechanism evidence",
                     "L": "link to captured symptom or effect", "X": "substantive rivals and conflicts",
                     "verdicts": ["supported", "refuted", "unknown", "conflict"]},
          "packets": blinded})
    write(destination / "private_mapping.json", {"mapping": mapping, "missing": missing,
                                                 "code_revision": plan["code_revision"]})
    write(destination / "review_template.json", {"reviews": [
        {"review_id": p["review_id"], "conditions": dict.fromkeys("BMLX", None),
         "references": [], "rationale": ""} for p in blinded]})
    return {"exported": len(blinded), "missing": len(missing),
            "scope": "blind_to_policy_metadata_not_guaranteed_blind_to_evidence_content"}


def assess(directory, ratings, official=None):
    packets = {p["review_id"]: p for p in read(directory / "review_packets.json")["packets"]}
    mapping = read(directory / "private_mapping.json")
    private = {r["review_id"]: r for r in mapping["mapping"]}
    scores = {(r["case"], r["arm"]): r["metrics"]["JRA"] for r in
              (official or {}).get("per_case_official_metrics", [])}
    seen, counts = set(), {}
    for row in ratings["reviews"]:
        key = row["review_id"]
        if key not in packets or key in seen or set(row["conditions"]) != set("BMLX"):
            raise ValueError("Unknown, duplicate, or invalid review ID")
        seen.add(key)
        verdicts = row["conditions"].values()
        if not all(v in {"supported", "refuted", "unknown", "conflict"} for v in verdicts):
            raise ValueError("Complete independent review required")
        available = {r["ref"] for r in packets[key]["observations"]}
        if not set(row["references"]) <= available or not row["rationale"].strip():
            raise ValueError("Invalid reference or missing rationale")
        if any(v == "supported" for v in verdicts) and not row["references"]:
            raise ValueError("Positive evidence judgments require observation references")
        identity = private[key]
        if identity["status"] != "accept":
            continue
        arm = counts.setdefault(identity["arm"], Counter())
        arm["reviewed_accepts"] += 1
        qualified = all(v == "supported" for v in verdicts)
        arm["evidence_qualified_accepts"] += qualified
        arm["evidence_insufficient_accepts"] += not qualified
        if (identity["case"], identity["arm"]) in scores:
            arm["reviewed_and_scored_accepts"] += 1
            arm["correct_and_evidence_qualified"] += qualified and scores[(identity["case"], identity["arm"])] == 1
    for row in mapping["mapping"]:
        if row["status"] == "accept":
            arm = counts.setdefault(row["arm"], Counter())
            arm["exported_accepts"] += 1
            arm["unreviewed_exported_accepts"] += row["review_id"] not in seen
    return {"scope": "independent_ratings_not_program_verdicts", "arms": {
        k: dict(v) | {"evidence_insufficient_rate_reviewed_only":
                      v["evidence_insufficient_accepts"]/v["reviewed_accepts"] if v["reviewed_accepts"] else None}
        for k, v in counts.items()}, "missing_packets": mapping["missing"],
        "reviewed_packets": len(seen), "exported_packets": len(packets)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("export")
    create.add_argument("--output", type=Path, required=True)
    create.add_argument("--destination", type=Path, required=True)
    create.add_argument("--seed", type=int, default=20261208)
    review = commands.add_parser("assess")
    review.add_argument("--directory", type=Path, required=True)
    review.add_argument("--ratings", type=Path, required=True)
    review.add_argument("--official", type=Path)
    review.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "export":
        result = export(args.output, args.destination, args.seed)
    else:
        result = assess(args.directory, read(args.ratings), read(args.official) if args.official else None)
        write(args.out, result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
