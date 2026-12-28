"""Matched snapshot development experiments, with separate post-run scoring.

prepare: freeze explicit development cases, settings, case fingerprints and arm order.
run: execute the frozen historical, factorial, or acquisition-only matrix.
report: summarize decisions and actual budgets without labels.
score: invoke the original Cloud-OpsBench evaluator on the unchanged native traces.

No API requests are made by prepare/report/score. The explicit run command
requires the approved model endpoint and credentials configured by adapters.
"""
import argparse
from collections import Counter
from contextlib import nullcontext
from hashlib import sha256
import json
import math
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from rca_layout import activate

activate()

from acquisition_trace import collect as collect_acquisition_trace, aggregate as aggregate_acquisition_trace

ROOT = Path(__file__).resolve().parents[3]
ARMS = ("historical", "strict", "bml_ablation")
FOUR_ARMS = ARMS + ("bml_direct_fill",)
FACTORIAL_ARMS = ("direct_autonomous", "cdea_autonomous", "direct_strict", "cdea_strict")
ACQUISITION_ARMS = FACTORIAL_ARMS[:2]
GRADED_ARMS = ACQUISITION_ARMS + ("direct_graded", "cdea_graded")
RANKED_ARMS = ("direct_autonomous", "legacy_cdea_autonomous", "cdea_autonomous",
               "direct_graded", "legacy_cdea_graded", "cdea_graded")
OBSERVABLE_ARMS = GRADED_ARMS + ("direct_observable", "cdea_observable")
SEMANTIC_ARMS = ("direct_semantic_shadow", "cdea_semantic_shadow", "direct_semantic_assisted", "cdea_semantic_assisted")
ALL_ARMS = FOUR_ARMS + FACTORIAL_ARMS + GRADED_ARMS[2:] + ("legacy_cdea_autonomous", "legacy_cdea_graded") + OBSERVABLE_ARMS[-2:] + SEMANTIC_ARMS
FACTORIAL_CONTRASTS = (("direct_autonomous", "cdea_autonomous"), ("direct_strict", "cdea_strict"),
                       ("direct_autonomous", "direct_strict"), ("cdea_autonomous", "cdea_strict"),
                       ("direct_autonomous", "cdea_strict"))
GRADED_CONTRASTS = (("direct_autonomous", "cdea_autonomous"), ("direct_graded", "cdea_graded"),
                    ("direct_autonomous", "direct_graded"), ("cdea_autonomous", "cdea_graded"),
                    ("direct_autonomous", "cdea_graded"))


RANKED_CONTRASTS = GRADED_CONTRASTS + (("direct_autonomous","legacy_cdea_autonomous"),
    ("legacy_cdea_autonomous","cdea_autonomous"), ("direct_graded","legacy_cdea_graded"),
    ("legacy_cdea_graded","cdea_graded"), ("legacy_cdea_autonomous","legacy_cdea_graded"))


OBSERVABLE_CONTRASTS = GRADED_CONTRASTS + (
    ("direct_graded","direct_observable"), ("cdea_graded","cdea_observable"),
    ("direct_observable","cdea_observable"), ("direct_autonomous","direct_observable"),
    ("cdea_autonomous","cdea_observable"), ("direct_autonomous","cdea_observable"))


SEMANTIC_CONTRASTS = ((SEMANTIC_ARMS[0],SEMANTIC_ARMS[1]),(SEMANTIC_ARMS[2],SEMANTIC_ARMS[3]),
                      (SEMANTIC_ARMS[0],SEMANTIC_ARMS[2]),(SEMANTIC_ARMS[1],SEMANTIC_ARMS[3]))


def semantic_mode(arm):
    return "assisted" if arm in SEMANTIC_ARMS[2:] else "shadow" if arm in SEMANTIC_ARMS[:2] else "off"


def contrasts(arms):
    return (SEMANTIC_CONTRASTS if tuple(arms)==SEMANTIC_ARMS else OBSERVABLE_CONTRASTS if tuple(arms)==OBSERVABLE_ARMS else
            RANKED_CONTRASTS if tuple(arms)==RANKED_ARMS else
            GRADED_CONTRASTS if tuple(arms)==GRADED_ARMS else FACTORIAL_CONTRASTS)


def ranking(arm):
    return "legacy" if arm.startswith("legacy_cdea_") else "quality"


def acquisition(arm):
    return "direct_fill" if arm in {"bml_direct_fill", "direct_autonomous", "direct_strict", "direct_graded", "direct_observable", "direct_semantic_shadow", "direct_semantic_assisted"} else "cdea"


def acceptance(arm):
    if arm in {"direct_autonomous", "cdea_autonomous", "legacy_cdea_autonomous"}:
        return "autonomous"
    if arm in {"direct_strict", "cdea_strict"}:
        return "strict"
    if arm in {"direct_graded", "cdea_graded", "legacy_cdea_graded"}:
        return "graded_bounded"
    if arm in {"direct_observable", "cdea_observable"} or arm in SEMANTIC_ARMS:
        return "observable_sufficient"
    return "bml_ablation" if arm == "bml_direct_fill" else arm
METRICS = ("CA", "FA", "JRA", "MC", "EOC", "ECR", "EE", "steps", "RAR", "invalid_actions")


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


def research_source_fingerprint(research=None):
    """Freeze current implementation bytes, including the restored source archive.

    Unlike the commit alone this also detects edits in an uncommitted checkout.
    Only runtime code, configuration, and actual archived source inputs count.
    """
    research = Path(research) if research is not None else ROOT / "research/rca_evidence"
    paths = [research / "configs/evidence_rules.json", research / "pilots/manifest.csv",
             research / "pilots/evidence/archive.tar.xz"]
    runtime = research / "runtime"
    paths.extend(p for p in runtime.rglob("*") if p.is_file()
                 and "__pycache__" not in p.parts
                 and p.suffix in {".py", ".json", ".yaml", ".yml", ".txt"}
                 and p.resolve().is_relative_to(runtime.resolve()))
    return {p.relative_to(research).as_posix(): sha_file(p) for p in sorted(set(paths))}


def load_cohort(path):
    raw = path.read_bytes()
    cohort = json.loads(raw)
    if (cohort.get("schema") != 1 or cohort.get("purpose") != "development_only_not_confirmatory_test"
            or not isinstance(cohort.get("cases"), list) or not cohort["cases"]
            or not all(isinstance(case, str) for case in cohort["cases"])):
        raise ValueError("Only explicit development cohorts are supported")
    return cohort["cases"], sha256(raw).hexdigest()


def load_expanded_cohort(path):
    cases, digest = load_cohort(path)
    detailed = read(path).get("provenance", {}).get("detailed_reads_this_development_sequence")
    if not isinstance(detailed, list) or not all(isinstance(c, str) for c in detailed):
        raise ValueError("Explicit detailed development exposure list required")
    return sorted(set(cases) | set(detailed)), digest


def validate_configuration(model, temperature, qwen, settings):
    keys = {"tools", "models", "diagnostic_tokens", "review_tokens"}
    if (not isinstance(model, str) or not model.strip() or type(qwen) is not bool
            or type(temperature) not in (float, int) or not math.isfinite(temperature)
            or not 0 <= temperature <= 2 or set(settings) != keys
            or any(type(v) is not int or v <= 0 for v in settings.values())):
        raise ValueError("Invalid model, temperature, or shared budget configuration")


def make_plan(root, cases, *, model, temperature, qwen, tools, models,
              diagnostic_tokens, review_tokens, seed, code_revision, include_cdea_ablation=False, cohort_sha256=None, validator_advisor=False, factorial=False, acquisition_only=False, graded_factorial=False, ranked_factorial=False, observable_factorial=False, semantic_factorial=False, progress_recovery="off"):
    from diagnostic_progress import MODES
    if progress_recovery not in MODES:
        raise ValueError("Unknown progress recovery mode")
    if progress_recovery == "planned_guidance" and not validator_advisor:
        raise ValueError("Planned recovery requires observed validator Advisor")
    if not cases or len(set(cases)) != len(cases):
        raise ValueError("Provide distinct explicit development cases")
    validate_configuration(model, temperature, qwen, dict(tools=tools, models=models,
                            diagnostic_tokens=diagnostic_tokens, review_tokens=review_tokens))
    if sum((factorial, include_cdea_ablation, acquisition_only, graded_factorial, ranked_factorial, observable_factorial, semantic_factorial)) > 1:
        raise ValueError("Choose only one experimental matrix")
    if ranked_factorial and not validator_advisor:
        raise ValueError("Ranking ablation requires shared observed validator Advisor")
    if (observable_factorial or semantic_factorial) and not validator_advisor:
        raise ValueError("Observable comparison requires observation-bound Advisor in every arm")
    selected_arms = (SEMANTIC_ARMS if semantic_factorial else OBSERVABLE_ARMS if observable_factorial else RANKED_ARMS if ranked_factorial else GRADED_ARMS if graded_factorial else ACQUISITION_ARMS if acquisition_only else FACTORIAL_ARMS if factorial else
                     FOUR_ARMS if include_cdea_ablation else ARMS)
    rng = random.Random(seed)
    order = sorted(cases)
    rng.shuffle(order)
    assignments = []
    for case in order:
        arms = list(selected_arms)
        rng.shuffle(arms)
        assignments.append({"case": case, "arms": arms, "files": case_fingerprint(root, case)})
    return {"schema": 1, "purpose": "development_only_not_confirmatory_test",
            "code_revision": code_revision, "native_source_fingerprint": native_source_fingerprint(root),
            "research_source_fingerprint": research_source_fingerprint(),
            "cohort_sha256": cohort_sha256, "seed": seed, "model": model,
            "temperature": temperature, "qwen": qwen, "arms": list(selected_arms),
            "settings": {"tools": tools, "models": models,
                         "diagnostic_tokens": diagnostic_tokens, "review_tokens": review_tokens},
            "assignments": assignments, **({"advisor_model": "observed_validator_batches"} if validator_advisor else {}),
            **({"progress_recovery": progress_recovery} if progress_recovery != "off" else {})}


def verify_plan(root, plan, code_revision):
    from diagnostic_progress import MODES
    if plan.get("progress_recovery", "off") not in MODES:
        raise ValueError("Unknown frozen progress recovery mode")
    if plan.get("progress_recovery") == "planned_guidance" and plan.get("advisor_model") != "observed_validator_batches":
        raise ValueError("Planned recovery requires observed validator Advisor")
    if (plan.get("schema") != 1 or plan.get("purpose") != "development_only_not_confirmatory_test"
            or plan["code_revision"] != code_revision
            or tuple(plan["arms"]) not in (ARMS, FOUR_ARMS, FACTORIAL_ARMS, ACQUISITION_ARMS, GRADED_ARMS, RANKED_ARMS, OBSERVABLE_ARMS, SEMANTIC_ARMS) or not plan["assignments"]):
        raise ValueError("Plan revision or schema mismatch")
    validate_configuration(plan["model"], plan["temperature"], plan["qwen"], plan["settings"])
    if "native_source_fingerprint" in plan and plan["native_source_fingerprint"] != native_source_fingerprint(root):
        raise ValueError("Native Agent, tools or evaluator source changed after planning")
    if "research_source_fingerprint" in plan and plan["research_source_fingerprint"] != research_source_fingerprint():
        raise ValueError("Research runtime source or archived inputs changed after planning")
    if plan.get("advisor_model", "legacy_flat") not in {"legacy_flat", "observed_validator_batches"}:
        raise ValueError("Unknown Advisor evidence model")
    if tuple(plan["arms"])==RANKED_ARMS and plan.get("advisor_model")!="observed_validator_batches":
        raise ValueError("Ranking ablation requires shared observed validator Advisor")
    if tuple(plan["arms"]) in (OBSERVABLE_ARMS, SEMANTIC_ARMS) and plan.get("advisor_model")!="observed_validator_batches":
        raise ValueError("Observable comparison requires observation-bound Advisor in every arm")
    cases = [a["case"] for a in plan["assignments"]]
    if len(set(cases)) != len(cases):
        raise ValueError("Duplicate planned case")
    for item in plan["assignments"]:
        if sorted(item["arms"]) != sorted(plan["arms"]) or item["files"] != case_fingerprint(root, item["case"]):
            raise ValueError("Plan or case data changed: " + item["case"])


def arm_path(output, case, arm):
    if arm not in ALL_ARMS or not re.fullmatch(r"boutique/[a-z_]+/\d+", case):
        raise ValueError("Invalid case or arm")
    return output / case / arm


def run_plan(root, plan, output, api_base, *, resume=False, acknowledge_strict_coverage_limit=False):
    from adapters import engine, model_client, model_configuration
    from asrs import snapshot_hooks
    from advisor_plan import validator_advice
    from cdea import ranking_mode, current_ranking
    from diagnostic_progress import progress_mode
    from semantic_shadow import semantic_shadow
    from experiment_execution import append_event, model_accounting, resume_boundary, session_error_path, bind_endpoint
    from independent_evidence import save_observations, capturing_hook
    import time

    verify_plan(root, plan, revision(ROOT))
    if tuple(plan["arms"]) == FACTORIAL_ARMS and not acknowledge_strict_coverage_limit:
        raise ValueError("Strict snapshot X has no coverage verifier; acknowledge exploratory abstention-only matrix")
    endpoint, _ = model_configuration(SimpleNamespace(api_base=api_base, model=plan["model"]))
    if "research_source_fingerprint" not in plan:
        raise ValueError("Prepare a new live plan with frozen research source fingerprints")
    attempted = resume_boundary(output, plan, resume=resume)
    bind_endpoint(output, endpoint, resume=resume)
    errors = []
    halted = None
    try:
        with engine(root) as runtime:
            import quota_online
            r = runtime.kernel.r
            settings = {arm: r.Settings(goal=r.SNAPSHOT_GOAL, acquisition=acquisition(arm), **plan["settings"])
                        for arm in plan["arms"]}
            args = SimpleNamespace(api_base=api_base, model=plan["model"], qwen=plan["qwen"],
                                   temperature=plan["temperature"])
            rules = runtime.component.load_rules()
            with model_client(args, runtime) as sdk:
                for item in plan["assignments"]:
                    if halted:
                        break
                    for arm in item["arms"]:
                        case = item["case"]
                        destination = arm_path(output, case, arm)
                        if (case, arm) in attempted or destination.exists():
                            continue
                        append_event(output, {"event": "started", "case": case, "arm": arm})
                        started = time.perf_counter()
                        try:
                            factory, captured = capturing_hook(snapshot_hooks(runtime,
                                strict=acceptance(arm) == "strict", bml_ablation=acceptance(arm) == "bml_ablation",
                                autonomous=acceptance(arm) == "autonomous", graded_bounded=acceptance(arm) == "graded_bounded",
                                observable=acceptance(arm) == "observable_sufficient",
                                semantic_assisted=semantic_mode(arm)=="assisted"))
                            advisor_context = (validator_advice(runtime.component, rules,
                                observable=acceptance(arm)=="observable_sufficient")
                                if plan.get("advisor_model") == "observed_validator_batches" else nullcontext())
                            semantic_context=semantic_shadow() if semantic_mode(arm)!="off" else nullcontext()
                            with advisor_context, ranking_mode(ranking(arm)), progress_mode(plan.get("progress_recovery", "off")), semantic_context:
                                result = runtime.kernel.dispatch(case, destination, settings[arm], sdk,
                                                                 factory, quota_online.QuotaContext)
                                ranking_used = current_ranking()
                            save_observations(destination, captured)
                            elapsed = time.perf_counter() - started
                            write(destination / "execution.json", {"elapsed_seconds": elapsed, "ranking_mode":ranking_used, **({"semantic_mode":semantic_mode(arm)} if arm in SEMANTIC_ARMS else {})})
                            event = {"event": "completed", "case": case, "arm": arm, "status": result["status"],
                                     "tools": result["tools"], "model_calls": result["model_calls"]}
                            append_event(output, event)
                            print(json.dumps(event), flush=True)
                        except Exception as exc:
                            # Provider errors may contain request details; keep only the type.
                            errors.append({"case": case, "arm": arm, "error": type(exc).__name__})
                            append_event(output, {"event": "error", **errors[-1]})
                            print(json.dumps(errors[-1]), flush=True)
                        accounting = model_accounting(destination / "model.jsonl")
                        if accounting["provider_stop"] is not None:
                            halted = {"case": case, "arm": arm, "http_status": accounting["provider_stop"]}
                            append_event(output, {"event": "provider_halt", **halted})
                            break
    finally:
        write(session_error_path(output), errors)


def arm_record(path, arm, case):
    result_path = path / "result.json"
    if not result_path.is_file():
        return None
    result = read(result_path)
    if result["case"] != case or (result["status"] == "accept") != bool(result["predictions"]):
        raise ValueError("Result identity or submission status differs from trace contract")
    if not (0 <= result["tools"] <= result["settings"]["tools"]
            and 0 <= result["model_calls"] <= result["settings"]["models"]):
        raise ValueError("Result budget exceeded")
    events = read(path / "reviews.json")
    ledger = read(path / "ledger.json")
    trace = read(path / "trace.json")
    gate = next((e["asrs_decision"] for e in reversed(events) if "asrs_decision" in e), {})
    if result["settings"].get("acquisition", "cdea") != acquisition(arm):
        raise ValueError("Result acquisition differs from planned arm")
    if gate and gate.get("acceptance_policy") != acceptance(arm):
        raise ValueError("Result policy differs from planned arm")
    conditions = gate.get("conditions", {}).get(gate.get("proposed"), {})
    terminal = next((e for e in reversed(events) if "asrs_decision" in e), {})
    if arm in SEMANTIC_ARMS:
        from semantic_experiment_guard import verify_semantic_result
        verify_semantic_result(path,semantic_mode(arm),result,events)
    if acceptance(arm) in {"strict", "bml_ablation"} and result["status"] == "accept":
        if (not gate or gate["decision"] != "accept"
                or acceptance(arm) == "strict" and any(conditions.get(k) != "supported" for k in "BMLX")
                or acceptance(arm) == "bml_ablation" and gate.get("qualification") != "local_attribution_not_exhaustive_exclusion"):
            raise ValueError("Accepted result lacks its required policy decision")
    if acceptance(arm) in {"graded_bounded", "observable_sufficient"} and result["status"] == "accept":
        qualified = gate.get("qualification")
        allowed = {"strict_global_exclusion", "bounded_local_configuration_not_global_exclusion"}
        if acceptance(arm)=="observable_sufficient":
            allowed.add("observable_local_attribution_not_global_exclusion")
        if (qualified=="observable_semantic_comparison_not_global_exclusion" and semantic_mode(arm)=="assisted"):
            # The separate guard above checks the actual matched numbered review,
            # current packet, native stalled gate and unchanged four-valued conditions.
            allowed.add(qualified)
        if (gate.get("decision") != "accept" or (qualified!="observable_semantic_comparison_not_global_exclusion" and any(conditions.get(k) != "supported" for k in "BML"))
                or qualified not in allowed
                or (qualified == "observable_local_attribution_not_global_exclusion"
                    and (gate.get("terminal_status") != "resolved_observable_local"
                         or conditions.get("X") not in {"unknown","supported"}
                         or (gate.get("observable_competition") or {}).get("qualified") is not True
                         or (gate.get("observable_competition") or {}).get("positive_or_unassessed_read_rivals")
                         or (gate.get("observable_competition") or {}).get("pending_discriminative_reads")))
                or (qualified == "strict_global_exclusion" and conditions.get("X") != "supported")
                or (qualified == "bounded_local_configuration_not_global_exclusion"
                    and (gate.get("bounded_certificate") or {}).get("X_local") != "supported")):
            raise ValueError("Graded acceptance lacks its declared evidence qualification")
    if acceptance(arm) == "autonomous" and result["status"] == "accept":
        if not any(e.get("asrs_policy") == "autonomous_format_only" and e.get("decision") == "accept" for e in events) or gate:
            raise ValueError("Autonomous result lacks the explicit format-only stopping event")
    from experiment_execution import model_accounting
    accounting = model_accounting(path / "model.jsonl")
    if accounting["journal_available"] and accounting["requests"] != result["model_calls"]:
        raise ValueError("Model request journal disagrees with charged model calls")
    execution = read(path / "execution.json") if (path / "execution.json").is_file() else {}
    elapsed = execution.get("elapsed_seconds")
    if (execution.get("ranking_mode") is not None or ranking(arm)=="legacy") and execution.get("ranking_mode")!=ranking(arm):
        raise ValueError("Result ranking mode differs from planned arm")
    advice_path = path / "advice.json"
    acquisition_trace = collect_acquisition_trace(read(advice_path) if advice_path.is_file() else None, events, trace)
    return {"case": case, "arm": arm, "status": result["status"], "tools": result["tools"],
            "acquisition_trace": acquisition_trace, "model_accounting": accounting,
            "elapsed_seconds": elapsed,
            "model_calls": result["model_calls"], "settings": result["settings"],
            "native_tool_steps": sum(s.get("action_type") == "tool" for s in trace["steps"]),
            "ledger_automatic_reads": sum(e["step"] < 0 for e in ledger),
            "conditions": conditions, "gate_reason": gate.get("reason"),
            "qualification": gate.get("qualification"), "terminal_status": gate.get("terminal_status"),
            "x_only_block": bool(result["status"] == "abstain"
                            and all(conditions.get(k) == "supported" for k in "BML")
                            and conditions.get("X") == "unknown")}


def mean(values):
    return sum(values) / len(values) if values else None


def summarize_records(cases, records, arms=ARMS):
    def comparable(settings):
        return {k: v for k, v in settings.items() if k != "acquisition"}
    by_case = {case: {arm: records.get((case, arm)) for arm in arms} for case in cases}
    paired = [case for case, arms in by_case.items() if all(arms.values())]
    for case in paired:
        if any(comparable(by_case[case][arm]["settings"]) != comparable(by_case[case][arms[0]]["settings"]) for arm in arms[1:]):
            raise ValueError("Compared arms used different settings: " + case)
    arm_summary = {}
    for arm in arms:
        completed = [r[arm] for r in by_case.values() if r[arm]]
        accepted = sum(r["status"] == "accept" for r in completed)
        arm_summary[arm] = {
            "completed": len(completed), "missing": len(cases) - len(completed),
            "status_counts": dict(Counter(r["status"] for r in completed)),
            "accept_rate_completed": accepted / len(completed) if completed else None,
            "accept_rate_planned_lower_bound": accepted / len(cases) if cases else None,
            "mean_charged_tools": mean([r["tools"] for r in completed]),
            "mean_model_calls": mean([r["model_calls"] for r in completed]),
            "mean_elapsed_seconds_measured_only": mean([r["elapsed_seconds"] for r in completed if r.get("elapsed_seconds") is not None]),
            "elapsed_measured_runs": sum(r.get("elapsed_seconds") is not None for r in completed),
            "mean_total_tokens_complete_usage_only": mean([r["model_accounting"]["total_tokens"] for r in completed if r.get("model_accounting", {}).get("total_tokens") is not None]),
            "complete_usage_runs": sum(r.get("model_accounting", {}).get("total_tokens") is not None for r in completed),
            "model_requests_with_missing_usage": sum(r.get("model_accounting", {}).get("usage_missing_requests") or 0 for r in completed),
            "model_journal_missing_runs": sum(not r.get("model_accounting", {}).get("journal_available") for r in completed),
            "mean_native_tool_steps": mean([r["native_tool_steps"] for r in completed]),
            "automatic_ledger_reads": sum(r["ledger_automatic_reads"] for r in completed),
            "x_only_abstentions": sum(r["x_only_block"] for r in completed),
            "gate_reasons": dict(Counter(r["gate_reason"] for r in completed if r["gate_reason"])),
            "terminal_statuses": dict(Counter(r["terminal_status"] for r in completed if r.get("terminal_status"))),
            "qualifications": dict(Counter(r["qualification"] for r in completed if r.get("qualification"))),
            "acquisition_trace": aggregate_acquisition_trace(completed),
        }
    transitions = {}
    baseline = arms[0]
    for arm in arms[1:]:
        transitions[arm] = {
            "status_pairs": dict(Counter(by_case[c][baseline]["status"] + "->" + by_case[c][arm]["status"] for c in paired)),
            "mean_paired_tool_delta": mean([by_case[c][arm]["tools"] - by_case[c][baseline]["tools"] for c in paired]),
            "mean_paired_model_delta": mean([by_case[c][arm]["model_calls"] - by_case[c][baseline]["model_calls"] for c in paired]),
        }
    acquisition_pair = [case for case, values in by_case.items()
                        if "bml_direct_fill" in values and values["bml_direct_fill"] and values["bml_ablation"]]
    acquisition_comparison = None
    if "bml_direct_fill" in arms:
        for case in acquisition_pair:
            if comparable(by_case[case]["bml_ablation"]["settings"]) != comparable(by_case[case]["bml_direct_fill"]["settings"]):
                raise ValueError("Acquisition pair settings differ: " + case)
        acquisition_comparison = {"paired_cases": len(acquisition_pair),
            "status_pairs": dict(Counter(by_case[c]["bml_direct_fill"]["status"] + "->" + by_case[c]["bml_ablation"]["status"] for c in acquisition_pair)),
            "mean_cdea_minus_direct_fill_tools": mean([by_case[c]["bml_ablation"]["tools"] - by_case[c]["bml_direct_fill"]["tools"] for c in acquisition_pair]),
            "mean_cdea_minus_direct_fill_models": mean([by_case[c]["bml_ablation"]["model_calls"] - by_case[c]["bml_direct_fill"]["model_calls"] for c in acquisition_pair])}
    factorial_comparison = {}
    if tuple(arms) in (FACTORIAL_ARMS, ACQUISITION_ARMS, GRADED_ARMS, RANKED_ARMS, OBSERVABLE_ARMS, SEMANTIC_ARMS):
        for left, right in contrasts(arms):
            if left not in arms or right not in arms:
                continue
            matched = [c for c in cases if by_case[c][left] and by_case[c][right]]
            if any(comparable(by_case[c][left]["settings"]) != comparable(by_case[c][right]["settings"]) for c in matched):
                raise ValueError("Factorial contrast settings differ")
            factorial_comparison[left + "->" + right] = {"paired_cases": len(matched),
                "status_pairs": dict(Counter(by_case[c][left]["status"] + "->" + by_case[c][right]["status"] for c in matched)),
                "mean_right_minus_left_tools": mean([by_case[c][right]["tools"]-by_case[c][left]["tools"] for c in matched]),
                "mean_right_minus_left_models": mean([by_case[c][right]["model_calls"]-by_case[c][left]["model_calls"] for c in matched])}
    return {"scope": "development_decisions_no_accuracy_claim", "planned_cases": len(cases),
            "factorial_comparison": factorial_comparison,
            "complete_three_arm_cases": sum(all(by_case[c].get(a) for a in ARMS) for c in cases),
            "complete_all_arm_cases": len(paired), "acquisition_comparison": acquisition_comparison, "arms": arm_summary,
            "paired_transitions": transitions,
            "note": "Charged reads and native tool steps are different; automatic evidence may reside in the ledger sidecar."}


def report(output):
    plan = read(output / "plan.json")
    cases = [a["case"] for a in plan["assignments"]]
    records = {(case, arm): arm_record(arm_path(output, case, arm), arm, case)
               for case in cases for arm in plan["arms"]}
    if tuple(plan["arms"])==RANKED_ARMS:
        for (case,arm),record in records.items():
            if record is not None:
                path=arm_path(output,case,arm)/"execution.json"
                if not path.is_file() or read(path).get("ranking_mode")!=ranking(arm):
                    raise ValueError("Missing or mismatched ranking ablation execution marker")
    for record in records.values():
        if record is not None and any(record["settings"].get(k) != v for k, v in plan["settings"].items()):
            raise ValueError("Completed run does not match the frozen budgets")
    return summarize_records(cases, records, tuple(plan["arms"]))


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
    for left, right in (("historical", "strict"), ("historical", "bml_ablation"), ("bml_direct_fill", "bml_ablation")) + FACTORIAL_CONTRASTS + RANKED_CONTRASTS + SEMANTIC_CONTRASTS:
        if left not in outcomes or right not in outcomes:
            continue
        pairs[left + "->" + right] = dict(Counter(
            outcomes[left][case] + "->" + outcomes[right][case] for case in cases))
    return {"arms": result, "outcome_transitions_all_planned": pairs}


def provisional_prediction(result, events):
    """Return only a terminal, actually reviewed provisional lead, not any draft."""
    if result.get("status") != "abstain" or result.get("predictions") or not events:
        return None
    event = events[-1]
    gate = event.get("asrs_decision", {})
    if gate.get("terminal_status") != "provisionally_resolved":
        return None
    pred = event.get("provisional_prediction")
    if (not isinstance(pred, dict) or not pred.get("fault_object") or not pred.get("root_cause")
            or gate.get("decision") != "abstain"
            or gate.get("provisional_candidate") != pred["root_cause"]+"@"+pred["fault_object"]
            or event.get("verdict") != "supported"
            or event.get("reviewed_candidate") != pred):
        raise ValueError("Provisional prediction lacks its terminal review qualification")
    return {k:pred[k] for k in ("fault_object","root_cause")}


def provisional_scores(root, output, plan, *, prediction_scores, load_ground_truth):
    """Supplementary lead-only scoring; never change the native trace or JRA."""
    rows, missing = [], []
    summaries = {}
    for arm in plan["arms"]:
        if acceptance(arm) != "graded_bounded":
            continue
        counts = Counter()
        for item in plan["assignments"]:
            case = item["case"]
            path = arm_path(output, case, arm)
            if not (path/"result.json").is_file() or not (path/"reviews.json").is_file():
                counts["missing_run"] += 1
                continue
            pred = provisional_prediction(read(path/"result.json"), read(path/"reviews.json"))
            if pred is None:
                counts["not_provisional"] += 1
                continue
            counts["provisional"] += 1
            _, category, name = case.split("/")
            label_root = root/"process-label/boutique"/category
            if not (label_root/name/"milestone.json").is_file():
                counts["unscored_provisional"] += 1
                missing.append({"case":case,"arm":arm,"reason":"missing_process_label"})
                continue
            metrics = prediction_scores([pred], load_ground_truth(label_root,name))
            counts["scored_provisional"] += 1
            counts["correct_provisional"] += metrics["JRA"] == 1
            rows.append({"case":case,"arm":arm,"metrics":metrics})
        n = len(plan["assignments"])
        summaries[arm] = {"counts":dict(counts),
            "provisional_coverage_planned":counts["provisional"]/n if n else None,
            "provisional_jra_scored_only":counts["correct_provisional"]/counts["scored_provisional"]
                 if counts["scored_provisional"] else None}
    return {"scope":"supplementary_terminal_provisional_lead_only_not_native_acceptance",
            "arms":summaries,"rows":rows,"missing":missing}


def score(root, output):
    """Post-run official metrics; labels are accessed only in this phase."""
    plan = read(output / "plan.json")
    verify_plan(root, plan, revision(ROOT))
    diagnostics = report(output)
    # Label-free telemetry is generated before any evaluator or label access.
    from asrs_runtime_audit import audit as audit_asrs_runtime
    runtime_decision_audit = audit_asrs_runtime(output)
    cases = [a["case"] for a in plan["assignments"]]
    sys.path.insert(0, str(root / "agents/cloudops_skill_agent"))
    from evaluation import evaluate_case, prediction_scores, load_ground_truth
    from asrs_draft_score import draft_scores

    details, statuses, missing = {}, {}, []
    with TemporaryDirectory(prefix="rca-dev-official-") as temp:
        for case in cases:
            _, category, name = case.split("/")
            label_root = root / "process-label/boutique" / category
            for arm in plan["arms"]:
                path = arm_path(output, case, arm)
                if (path / "result.json").is_file():
                    statuses[(case, arm)] = read(path / "result.json")["status"]
                if not (path / "result.json").is_file() or not (path / "trace.json").is_file():
                    missing.append({"case": case, "arm": arm, "reason": "missing_run"})
                    continue
                if not (label_root / name / "milestone.json").is_file():
                    missing.append({"case": case, "arm": arm, "reason": "missing_process_label"})
                    continue
                # Preserve the official evaluator's path and scoring convention.
                # Copy the native trace, do not inject sidecar reads or rerank.
                agent_root = Path(temp) / arm / category
                target = agent_root / name / (name + ".json")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path / "trace.json", target)
                detail = evaluate_case(name, label_root, agent_root)
                details[(case, arm)] = detail["metrics"]
    common = [case for case in cases if all((case, arm) in details for arm in plan["arms"])]
    acquisition_cases = [case for case in cases if (case, 'bml_ablation') in details and (case, 'bml_direct_fill') in details]
    acquisition_metrics = {metric: mean([details[(c, 'bml_ablation')][metric] - details[(c, 'bml_direct_fill')][metric] for c in acquisition_cases]) for metric in METRICS} if 'bml_direct_fill' in plan['arms'] else None
    factorial_metrics = {}
    if tuple(plan["arms"]) in (FACTORIAL_ARMS, ACQUISITION_ARMS, GRADED_ARMS, RANKED_ARMS, OBSERVABLE_ARMS, SEMANTIC_ARMS):
        for left, right in contrasts(plan["arms"]):
            if left not in plan["arms"] or right not in plan["arms"]:
                continue
            matched = [c for c in cases if (c, left) in details and (c, right) in details]
            factorial_metrics[left + "->" + right] = {"paired_cases": len(matched),
                "right_minus_left": {m: mean([details[(c, right)][m]-details[(c, left)][m] for c in matched]) for m in METRICS}}
    return {"scope": "official_evaluator_on_unchanged_native_traces",
            "runtime_decision_audit": runtime_decision_audit,
            "supplementary_terminal_draft_scores": draft_scores(root, output, plan,
                prediction_scores=prediction_scores, load_ground_truth=load_ground_truth),
            "supplementary_provisional_scores": provisional_scores(root, output, plan,
                prediction_scores=prediction_scores, load_ground_truth=load_ground_truth),
            "factorial_metrics": factorial_metrics,
            "planned_cases": len(cases), "common_scored_cases": len(common),
            "missing": missing, "per_case_official_metrics": [{"case": c, "arm": a, "metrics": metrics}
                for (c, a), metrics in sorted(details.items())],
            "acquisition_paired_cases": len(acquisition_cases),
            "cdea_minus_direct_fill_official_metrics": acquisition_metrics,
            "planned_outcomes": scored_outcomes(cases, plan["arms"], details, statuses), "metrics_on_common_cases": {
                arm: {metric: mean([details[(case, arm)][metric] for case in common]) for metric in METRICS}
                for arm in plan["arms"]}, "diagnostics": diagnostics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=ROOT)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare")
    selection = prepare.add_mutually_exclusive_group(required=True)
    selection.add_argument("--case", action="append")
    selection.add_argument("--cohort", type=Path, help="Explicit exposed development cohort JSON")
    selection.add_argument("--expanded-cohort", type=Path, help="Union of explicit development cases and detailed exposure list")
    prepare.add_argument("--plan", type=Path, required=True)
    prepare.add_argument("--model", required=True)
    prepare.add_argument("--temperature", type=float, default=0.6)
    prepare.add_argument("--qwen", action="store_true")
    prepare.add_argument("--tools", type=int, default=50, help="Shared development safety ceiling, not a target")
    prepare.add_argument("--models", type=int, default=100, help="Shared development safety ceiling including reviews, not a target")
    prepare.add_argument("--diagnostic-tokens", type=int, default=550)
    prepare.add_argument("--review-tokens", type=int, default=550)
    matrix = prepare.add_mutually_exclusive_group()
    matrix.add_argument("--include-cdea-ablation", action="store_true")
    matrix.add_argument("--factorial", action="store_true", help="A/B/C/D autonomous vs strict, direct-fill vs CDEA")
    matrix.add_argument("--graded-factorial", action="store_true", help="Exploratory autonomous vs graded local discrimination; not global X")
    matrix.add_argument("--ranked-factorial", action="store_true", help="Six arms: direct, legacy and quality ranking crossed with autonomous and graded acceptance")
    matrix.add_argument("--observable-factorial", action="store_true", help="Six arms: autonomous, graded and observable acceptance crossed with direct and CDEA acquisition")
    matrix.add_argument("--semantic-factorial", action="store_true", help="Matched semantic shadow versus active stopping crossed with direct and CDEA acquisition")
    matrix.add_argument("--acquisition-only", action="store_true", help="A/B autonomous pair for first live RQ1 development pilot")
    prepare.add_argument("--validator-advisor", action="store_true",
                         help="Use observed validator read batches in every experimental arm")
    prepare.add_argument("--seed", type=int, default=20261208)
    prepare.add_argument("--progress-recovery", choices=("off", "shadow", "guidance", "planned_guidance"), default="off")
    check = commands.add_parser("preflight")
    check.add_argument("--plan", type=Path, required=True)
    check.add_argument("--out", type=Path, required=True)
    check.add_argument("--api-base")
    execute = commands.add_parser("run")
    execute.add_argument("--plan", type=Path, required=True)
    execute.add_argument("--output", type=Path, required=True)
    execute.add_argument("--api-base")
    execute.add_argument("--resume", action="store_true", help="Run untouched assignments only; never reissue attempted arms")
    execute.add_argument("--acknowledge-strict-coverage-limit", action="store_true",
                         help="Factorial strict arms are exploratory abstention controls until X coverage is implementable")
    for name in ("report", "score"):
        command = commands.add_parser(name)
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.data_root.resolve()
    if args.command == "prepare":
        cases, cohort_sha256 = (load_expanded_cohort(args.expanded_cohort) if args.expanded_cohort else
                                load_cohort(args.cohort) if args.cohort else (args.case, None))
        plan = make_plan(root, cases, model=args.model, temperature=args.temperature,
                         qwen=args.qwen, tools=args.tools, models=args.models,
                         diagnostic_tokens=args.diagnostic_tokens, review_tokens=args.review_tokens,
                         seed=args.seed, code_revision=revision(ROOT), include_cdea_ablation=args.include_cdea_ablation,
                         cohort_sha256=cohort_sha256, validator_advisor=args.validator_advisor, factorial=args.factorial,
                         acquisition_only=args.acquisition_only, graded_factorial=args.graded_factorial, ranked_factorial=args.ranked_factorial, observable_factorial=args.observable_factorial, semantic_factorial=args.semantic_factorial,
                         progress_recovery=args.progress_recovery)
        write(args.plan, plan)
        print(json.dumps({"cases": len(plan["assignments"]), "arms": plan["arms"], "plan": str(args.plan)}))
    elif args.command == "preflight":
        from experiment_preflight import preflight
        result = preflight(root, read(args.plan), args.api_base)
        write(args.out, result)
        print(json.dumps(result, ensure_ascii=False))
    elif args.command == "run":
        run_plan(root, read(args.plan), args.output, args.api_base, resume=args.resume,
                 acknowledge_strict_coverage_limit=args.acknowledge_strict_coverage_limit)
    else:
        result = report(args.output) if args.command == "report" else score(root, args.output)
        write(args.out, result)
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
