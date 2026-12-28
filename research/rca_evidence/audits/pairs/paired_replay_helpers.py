"""Data conventions for the frozen offline comparisons. No runtime imports."""
from hashlib import sha256
import json
from types import SimpleNamespace


def digest(value):
    return sha256(json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode()).hexdigest()


def cases_at(root):
    # Both manifests belong to the pinned checkout, never the caller's branch.
    path = root / "research/rca_evidence/runtime"
    cohort = json.loads((path / "development_cohort.json").read_text())
    pilot = json.loads((path / "graded_pilot_cohort.json").read_text())
    return sorted(
        set(cohort["cases"])
        | set(cohort["provenance"]["detailed_reads_this_development_sequence"])
        | set(pilot["cases"])
        | set(pilot["provenance"]["additional_detailed_reads_stage28"])
    )


def append(ledger, registry, tool, args):
    # Match native ToolExecutor string representation. No raw output export.
    try:
        raw = str(registry[tool]._run(**args))
        error = None
    except (ValueError, TypeError, KeyError) as exc:
        raw, error = "", type(exc).__name__
    ledger.append(SimpleNamespace(
        step_id=len(ledger.entries) + 1, action_type="tool",
        action_name=tool, action_input=args, observation=raw, error=error,
    ))


def summarize_plan(plan):
    comparison = plan["policy_comparison"]
    quality = plan.get("quality_priority", {})
    joint = plan.get("joint_priority", {})
    return {
        "pool": digest(sorted(plan["pool"], key=lambda x: x["signature"])),
        "selected": digest(plan["selected"]),
        "cdea": digest(comparison["cdea"]),
        "direct": digest(comparison["direct_fill"]),
        "feasible": comparison["feasible_actions"],
        "status": comparison["status"],
        "quality": quality.get("status"),
        "quality_changed": quality.get("changed_selection", False),
        "joint": joint.get("status"),
        "joint_changed": joint.get("changed_selection", False),
    }
