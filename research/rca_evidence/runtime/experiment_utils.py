"""Shared experiment bookkeeping; no model calls or historical runners."""
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[3]
METRICS = ("CA", "FA", "JRA", "MC", "EOC", "ECR", "EE", "steps", "RAR", "invalid_actions")
ARMS = ("native_baseline","native_cdea","native_asrs","native_cdea_asrs")

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2, sort_keys=True)

def sha_file(path):
    return sha256(path.read_bytes()).hexdigest() if path.is_file() else None

def revision(root):
    result = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                            check=True, capture_output=True, text=True)
    return result.stdout.strip()

def case_path(root, case):
    if not re.fullmatch(r"boutique/[a-z_]+/\d+", case):
        raise ValueError("Expected an explicit boutique/<category>/<case> identifier")
    path = (root / "benchmark" / case).resolve()
    if not path.is_relative_to((root / "benchmark").resolve()) or not (path / "tool_cache.json").is_file():
        raise ValueError("Benchmark case not found: " + case)
    return path

def case_fingerprint(root, case):
    path = case_path(root, case)
    files = {name: sha_file(path / name) for name in ("tool_cache.json", "raw_data/logs.json", "metadata.json")}
    # Hash metadata bytes only; no result field is parsed before scoring.
    # The code directory is tool-visible snapshot data, not a label source.
    code = path / "code"
    if code.is_dir():
        for source in sorted(code.rglob("*")):
            if source.is_file() and source.resolve().is_relative_to(code.resolve()):
                files[source.relative_to(path).as_posix()] = sha_file(source)
    return files

def native_source_fingerprint(root):
    """Bind tool, harness, skills and official evaluator inputs, not credentials."""
    native = root / "agents" / "cloudops_skill_agent"
    files = {}
    for folder in ("harness", "runtime", "tools", "evaluation_utils"):
        base = native / folder
        if base.is_dir():
            for path in sorted(base.rglob("*")):
                if (path.is_file() and "__pycache__" not in path.parts
                        and path.suffix in {".py", ".json", ".yaml", ".yml", ".md", ".txt"}
                        and path.resolve().is_relative_to(native.resolve())):
                    files[path.relative_to(native).as_posix()] = sha_file(path)
    for name in ("run.py", "evaluation.py"):
        if (native / name).is_file():
            files[name] = sha_file(native / name)
    return files

def load_cohort(path):
    raw = path.read_bytes()
    cohort = json.loads(raw)
    if (cohort.get("schema") != 1 or cohort.get("purpose") != "development_only_not_confirmatory_test"
            or not isinstance(cohort.get("cases"), list) or not cohort["cases"]
            or not all(isinstance(case, str) for case in cohort["cases"])):
        raise ValueError("Only explicit development cohorts are supported")
    return cohort["cases"], sha256(raw).hexdigest()

def validate_configuration(model, temperature, qwen, settings):
    keys = {"tools", "models", "diagnostic_tokens", "review_tokens"}
    if (not isinstance(model, str) or not model.strip() or type(qwen) is not bool
            or type(temperature) not in (float, int) or not math.isfinite(temperature)
            or not 0 <= temperature <= 2 or set(settings) != keys
            or any(type(v) is not int or v <= 0 for v in settings.values())):
        raise ValueError("Invalid model, temperature, or shared budget configuration")

def mean(values):
    return sum(values) / len(values) if values else None

def research_source_fingerprint(research=None):
    """Freeze the actual current source and configurations, not archived results."""
    research = Path(research) if research is not None else ROOT / "research/rca_evidence"
    paths = [p for p in research.glob("*.json") if p.is_file()]
    runtime = research / "runtime"
    paths.extend(p for p in runtime.rglob("*") if p.is_file()
                 and "__pycache__" not in p.parts
                 and p.suffix in {".py", ".json", ".yaml", ".yml", ".txt"}
                 and p.resolve().is_relative_to(runtime.resolve()))
    return {p.relative_to(research).as_posix(): sha_file(p) for p in sorted(set(paths))}


def arm_path(output, case, arm):
    if arm not in ARMS or not re.fullmatch(r"boutique/[a-z_]+/\d+", case):
        raise ValueError("Invalid case or arm")
    return Path(output) / case / arm


def scored_outcomes(cases, arms, metrics, statuses):
    """Keep planned-case denominators and selective accuracy explicit.

    Missing scores are not measured failures. Assign zero only for an
    explicitly labelled lower bound, and keep counts separate.
    """
    result = {}
    outcomes = {}
    for arm in arms:
        labels = {}
        for case in cases:
            key = (case, arm)
            status = statuses.get(key)
            score = metrics.get(key)
            if status is None:
                outcome = "missing_run"
            elif status != "accept":
                outcome = "not_accepted" if score is not None else "not_accepted_unscored"
                if score is not None and score["JRA"] != 0:
                    raise ValueError("Non-accepted native trace received joint prediction credit")
            elif score is None:
                outcome = "accepted_unscored"
            elif score["JRA"] == 1:
                outcome = "correct_accept"
            else:
                outcome = "wrong_accept"
            labels[case] = outcome
        outcomes[arm] = labels
        counts = Counter(labels.values())
        accepted = counts["correct_accept"] + counts["wrong_accept"] + counts["accepted_unscored"]
        scored_accepted = counts["correct_accept"] + counts["wrong_accept"]
        n = len(cases)
        result[arm] = {
            "planned_cases": n, "outcome_counts": dict(counts),
            "accept_coverage_planned": accepted / n if n else None,
            "accepted_accuracy_scored_only": counts["correct_accept"] / scored_accepted if scored_accepted else None,
            "accepted_error_rate_scored_only": counts["wrong_accept"] / scored_accepted if scored_accepted else None,
            "accepted_unscored": counts["accepted_unscored"],
            "scored_cases": sum((case, arm) in metrics for case in cases),
            "jra_planned_lower_bound": counts["correct_accept"] / n if n else None,
            "jra_planned_upper_bound": (counts["correct_accept"] + counts["accepted_unscored"] + counts["missing_run"]) / n if n else None,
        }
    pairs = {}
    for left, right in ((ARMS[0], ARMS[1]), (ARMS[0], ARMS[2]), (ARMS[0], ARMS[3]), (ARMS[1], ARMS[3]), (ARMS[2], ARMS[3])):
        if left not in outcomes or right not in outcomes:
            continue
        pairs[left + "->" + right] = dict(Counter(
            outcomes[left][case] + "->" + outcomes[right][case] for case in cases))
    return {"arms": result, "outcome_transitions_all_planned": pairs}

