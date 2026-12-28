"""Offline only. Keep private prompts, model reasoning, credentials and raw tools out of reports."""

from contextlib import redirect_stdout
from io import StringIO
import json
import os
import re
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import native_main_experiment as n
from branch_ledger import SELECT, need, paths
from cdea_gap_guidance import MARKER, render
from cdea_integrated import verify
from gap_native81_score import audit
from native_treatment import execute
from node_event_preflight import Fixture
from quiet_native79_score import check_run, compare, unpack
from shared_output_protocol import REMINDER

STUDY = "ea7e0064554e811752af1c1c456077f2756929cb278a9708502e038af6ad7584"


def replay(case, arm, study, original):
    steps = original["steps"]
    with TemporaryDirectory() as temp, redirect_stdout(StringIO()):
        path = Path(temp) / "v2"
        offline = Fixture([s["raw_model_output"] for s in steps])
        execute(
            n.ROOT,
            case,
            path,
            cdea=True,
            asrs=False,
            settings=study["settings"],
            model=study["model"],
            temperature=study["temperature"],
            qwen=False,
            sdk=offline,
            shared_output_protocol=True,
            evidence_guidance=True,
        )
        trace, entries, advice = [n.read(path / (key + ".json")) for key in ("trace", "ledger", "advice")]
        verify(trace, entries, advice)
        notices = {r["request"]: render(r["packet"]) for r in advice if r.get("packet")}
        need(len(steps) == offline.calls == len(trace["steps"]), "Reply count")
        for i, (s, t) in enumerate(zip(steps, trace["steps"], strict=True), 1):
            extra = notices.get(i, "") if arm == "native_baseline" else ""
            need(
                s["prompt"][: -len(REMINDER)] + extra + REMINDER == t["prompt"]
                and all(
                    s.get(k) == t.get(k)
                    for k in (
                        "action_type",
                        "action_name",
                        "action_input",
                        "observation",
                        "error",
                        "raw_model_output",
                    )
                ),
                "Replay mismatch",
            )
        effects = audit(case, original, advice, entries)
        for item in effects["opportunities"]:
            packet = advice[item["request"] - 2]["packet"]
            if item["kind"] == "reuse":
                item["comparison"] = (
                    "node_filters"
                    if "minimal_relaxations" in packet
                    else "topology"
                    if "test" in packet
                    else "address"
                    if "observation" in packet
                    else "reuse"
                )
        return dict(hypothetical=arm == "native_baseline", **effects)


def public_actions(trace):
    """Whitelist only names of public tool types. Never log free-form tool arguments."""
    known = {
        "GetResources",
        "DescribeResource",
        "GetClusterConfiguration",
        "GetAlerts",
        "GetRecentLogs",
        "GetErrorLogs",
        "GetAppYAML",
        "GetServiceDependencies",
        "CheckServiceConnectivity",
        "GetSourceCode",
        "ListCodeFiles",
        "GetTrace",
        "GetMetrics",
        "SelectSymptom",
        "Submit",
    }
    resources = {
        "service",
        "deployment",
        "pod",
        "replicaset",
        "resourcequota",
        "node",
        "endpoint",
        "serviceaccount",
        "event",
        "namespace",
        "configmap",
    }
    out = []
    for step in trace["steps"]:
        args = step.get("action_input") or {}
        name = step.get("action_name")
        tag = name if name in known else "other"
        kind = args.get("resource_type") if isinstance(args, dict) else None
        if isinstance(kind, str) and kind.lower().rstrip("s") in resources:
            tag += "/" + kind.lower()
        out.append(tag)
    return out


def ranked(trace, case):
    from evaluation import extract_final_answer_payload, load_ground_truth, prediction_scores
    from runtime.contracts import root_cause_list_str

    allowed = set(re.findall(r"(?m)^- ([a-z_0-9]+) ", root_cause_list_str))
    _, category, name = case.split("/")
    target = load_ground_truth(n.ROOT / "process-label/boutique" / category, name)
    payload, _ = extract_final_answer_payload(trace)
    items = (payload or {}).get("top_3_predictions") or []
    return [
        dict(
            cause=p.get("root_cause") if p.get("root_cause") in allowed else "other",
            **prediction_scores([p], target),
        )
        for p in items[:3]
        if isinstance(p, dict)
    ]


def summarize(out, study, seq, data, account):
    need(study["plan_id"] == STUDY and len(seq) == 8, "Unexpected study")
    shutil.copyfile(out / "frozen-native-plan.json", out / "plan.json")
    with redirect_stdout(StringIO()):
        scored = n.score(n.ROOT, out)
    metrics = {(s["case"], s["arm"]): s["metrics"] for s in scored["per_case_metrics"]}
    need(set(metrics) == set(data), "Missing score")
    rows = []
    for case, arm in seq:
        row = dict(case=case, arm=arm, status="incomplete")
        rows.append(row)
        if (case, arm) not in data:
            continue
        path, rec, calls, trace, cost = data[case, arm]
        need(rec["automatic_reads"] == 0, "Unexpected automatic reads")
        if arm == "native_baseline":
            need(all(MARKER not in s["prompt"] for s in trace["steps"]), "Contaminated control")
        row.update(
            status=rec["status"],
            metrics=metrics[case, arm],
            tools=rec["tools"],
            calls=len(calls),
            tokens=rec["model_accounting"]["total_tokens"],
            debit=cost,
            seconds=round(n.read(path / "execution.json")["elapsed_seconds"], 2),
            actions=public_actions(trace),
            ranks=ranked(trace, case) if rec["status"] == "accept" else [],
        )
        try:
            row["evidence"] = replay(case, arm, study, trace)
        except Exception as exc:
            # A secondary replay failure must not discard the primary outcome.
            row["replay_error"] = type(exc).__name__
    pairs = {}
    for x in study["assignments"]:
        case = x["case"]
        if all((case, arm) in data for arm in study["arms"]):
            pairs[case] = compare(*[data[case, arm][3]["steps"] for arm in study["arms"]])
    return dict(
        account=account,
        planned=len(seq),
        complete=len(data),
        rows=rows,
        pairs=pairs,
        common=scored["metrics_on_common_cases"],
    )


def main(root):
    repo = Path(os.environ["GITHUB_WORKSPACE"]) / "report"
    out = unpack(Path(os.environ["RUNNER_TEMP"]) / "native94.tar.gz", root)
    result = summarize(
        out, *check_run(out, repo / paths(SELECT), os.environ["PLAN94"], os.environ["RUN94"], phase=94)
    )
    for row in result.pop("rows"):
        print("ROW94", json.dumps(row, separators=(",", ":")))
    print("SUMMARY94", json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        main(Path(temp))
