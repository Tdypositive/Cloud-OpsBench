"""Score frozen native v3 pairs, verify prompt delivery and disclose only aggregates per step."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import cdea_state_summary as summary
import native_main_experiment as n
from branch_ledger import SELECT, need, paths
from integrated94_score import public_actions, ranked
from native_treatment import execute
from node_event_preflight import Fixture
from quiet_native79_score import check_run, compare, unpack, first_difference
from shared_output_protocol import REMINDER


def replay(case, arm, study, original):
    steps = original["steps"]
    events = []
    from replay98 import bound, canonical, registry
    project = summary.project
    reg = registry(case.split("/")[1:])
    seen = set()

    def capture(ledger, history, advice, prompt, fmt):
        kind, data, refs = project(ledger, history, advice, prompt, fmt)
        block = summary.render(kind, data, refs)
        changes = ledger.state["P"]["changes"] if history and history[-1].action_type == "tool" else []
        check = (advice.get("packet") or {}).get("check")
        ns = ledger.namespace
        expected = canonical(check["tool"], check["arguments"], reg, ns) if check else None
        step = steps[len(events)]
        choice = (canonical(step["action_name"], step["action_input"], reg, ns)
                  if step["action_type"]=="tool" else None)
        events.append(dict(block=block, offered=bool(check), matched=bool(expected and expected==choice),
                           repeated=bool(choice and choice in seen), bm=len(bound(ledger)), reason="length" if data and not block else kind,
                           refs=refs if block else [], candidates=len(ledger.state["V"]),
                           v3=advice.get("reason", "initial"),
                           delta=sorted([axis, old or "unknown", new or "unknown"] for _,axis,old,new in changes)))
        if choice:
            seen.add(choice)
        return kind, data, refs

    with TemporaryDirectory() as temp, redirect_stdout(StringIO()), patch.object(summary, "project", capture):
        offline = Fixture([s["raw_model_output"] for s in steps])
        execute(n.ROOT, case, Path(temp)/"verify", cdea=True, asrs=False, settings=study["settings"],
                model=study["model"], temperature=study["temperature"], qwen=False, sdk=offline,
                shared_output_protocol=True, evidence_guidance=True, address_guidance=True, state_summary=True)
        replayed = n.read(Path(temp)/"verify"/"trace.json")["steps"]
    from evaluation import load_process_annotation, agent_trajectory, evaluate_trajectory
    from harness.context import ContextBuilder
    _, family, name = case.split("/")
    ann = load_process_annotation(n.ROOT/"process-label"/"boutique"/family, name)
    established = set()
    for i, (s,t,e) in enumerate(zip(steps,replayed,events,strict=True)):
        block = e.pop("block")
        delivered = arm == "native_cdea" and bool(block)
        expected = s["prompt"] if arm == "native_cdea" else s["prompt"].removesuffix(REMINDER)+block+REMINDER
        need(t["prompt"] == expected and all(s.get(k)==t.get(k) for k in
             ("action_type","action_name","action_input","observation","error","raw_model_output")), "Replay drift")
        if delivered:
            for ref in e["refs"]:
                source = steps[ref-1]
                need(0 < ref <= i and source["step_id"] == ref and not source.get("error")
                     and source["action_type"] == "tool" and source["observation"]
                     and ContextBuilder._format_step(SimpleNamespace(**source)) in s["prompt"],
                     "Unverified summary source")
        e.update(request=i+1, delivered=delivered, chars=len(block) if delivered else 0)
        if s["action_type"]=="tool":
            prefix = [x for x in steps[:i+1] if x["action_type"]=="tool"]
            state = evaluate_trajectory(ann, agent_trajectory(dict(steps=prefix)))
            now = set(state.established_ids)-set(state.manual_review_milestones)
            e["added"] = len(now-established)
            established |= now
            e["visible_next"] = (ContextBuilder._format_step(SimpleNamespace(**s)) in steps[i+1]["prompt"]
                                 if i+1<len(steps) else None)
    return events


def first_pick(trace):
    from evaluation import extract_final_answer_payload, normalize_text
    payload, _ = extract_final_answer_payload(trace)
    predictions = (payload or {}).get("top_3_predictions")
    if predictions and isinstance(predictions[0], dict):
        return tuple(normalize_text(predictions[0].get(k)) for k in ("fault_object","root_cause"))
    return None


def summarize(out, study, seq, data, account):
    need(study["state_summary_pair"] and len(seq) == 8, "Unexpected study")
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
            need(all(summary.MARK not in s["prompt"] for s in trace["steps"]), "Contaminated control")
        row.update(
            status=rec["status"],
            metrics=metrics[case, arm],
            tools=rec["tools"],
            calls=len(calls),
            steps=len(trace["steps"]),
            prompt=sum(c["usage"]["prompt_tokens"] for c in calls),
            reasoning=sum((c["usage"].get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
                          for c in calls),
            output=sum(c["usage"]["completion_tokens"] for c in calls),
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
            a,b = [data[case, arm][3]["steps"] for arm in study["arms"]]
            pairs[case] = compare(a,b)
            pairs[case]["first_summary"] = next((i for i,s in enumerate(b,1)
                                                  if summary.MARK in s["prompt"]),None)
            first = pairs[case]["first_summary"]
            if first and first <= len(a):
                baseline = b[first-1]["prompt"].split(summary.MARK)[0]+REMINDER
                pairs[case]["same_input_without_first_summary"] = baseline == a[first-1]["prompt"]
            left, right = [first_pick(data[case, arm][3]) for arm in study["arms"]]
            if left and right:
                pairs[case].update(same_object=left[0]==right[0], same_mechanism=left[1]==right[1])
            pairs[case]["first_action"] = first_difference(*[
                [(s.get("action_type"),s.get("action_name"),s.get("action_input")) for s in seqs]
                for seqs in (a,b)])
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
    out = unpack(Path(os.environ["RUNNER_TEMP"]) / "native1003.tar.gz", root)
    result = summarize(
        out, *check_run(out, repo / paths(SELECT), os.environ["PLAN1003"], os.environ["RUN1003"], phase="100.3")
    )
    for row in result.pop("rows"):
        print("ROW1003", json.dumps(row, separators=(",", ":")))
    print("SUMMARY1003", json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        main(Path(temp))
