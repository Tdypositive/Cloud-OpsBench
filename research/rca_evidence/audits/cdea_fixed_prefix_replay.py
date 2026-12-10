"""Round-13 fixed-prefix policy replay with isolated read-only snapshot probes; no model calls.

The observed historical path is immutable. Compare only reconstructable
decisions on their actual prior evidence. Isolated selected-action snapshot
probes never feed returns into the historical prefix or model.
Export counts only; no prompts, source contents, tool arguments or secrets.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace

MARKER = "## Recorded CDEA automatic observations\n"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verified_receipts(path):
    entries = read(path / "ledger.json")
    rows = read(path / "observations.json")
    assert len({e["step"] for e in entries}) == len(entries)
    for e, row in zip(entries, rows, strict=True):
        assert (e["step"], e["tool"], e["args"], e["status"], e["error"], e["observation_sha256"]) == (
            row["step"], row["tool"], row["arguments"], row["status"], row["error"], row["observation_sha256"])
        assert sha256(row["observation"].encode()).hexdigest() == e["observation_sha256"]
    return entries, rows


def request_audit(path, entries, rows):
    by_ref = {r["step"]: r for r in rows}
    counts = Counter()
    seen = set()
    for line in (path / "model.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        prompt = row["prompt"]
        assert sha256(prompt.encode()).hexdigest() == row["prompt_sha256"]
        if row.get("request_kind") == "performance_semantic_shadow":
            continue
        if MARKER not in prompt:
            continue
        visible = json.loads(prompt.rsplit(MARKER, 1)[1])
        refs = set()
        for item in visible:
            ref = item["ref"]
            r = by_ref[ref]
            assert ref < 0 and ref not in refs
            assert (item["tool"], item["arguments"], item["observation"]) == (
                r["tool"], r["arguments"], r["observation"])
            refs.add(ref)
            length = len(item["observation"])
            counts["raw_observation_chars_exposed"] += length
            counts["receipt_exposures"] += 1
            if ref in seen:
                counts["repeated_across_requests_chars"] += length
                counts["repeated_across_requests_exposures"] += 1
        counts["requests_with_automatic_receipts"] += 1
        counts["automatic_block_chars"] += len(prompt.rsplit(MARKER, 1)[1])
        counts["max_automatic_block_chars"] = max(counts["max_automatic_block_chars"], len(prompt.rsplit(MARKER, 1)[1]))
        seen.update(refs)
    counts["unique_visible_automatic_receipts"] = len(seen)
    # Reuse episodes are historical trace events, not new evidence.
    trace = read(path / "trace.json")
    streak = 0
    for step in trace["steps"]:
        if step.get("action_type") == "internal" and step.get("action_name") == "ReuseObservation":
            streak += 1
            counts["reuse_actions"] += 1
            counts["max_consecutive_reuse_actions"] = max(counts["max_consecutive_reuse_actions"], streak)
            if streak == 2:
                counts["reuse_streak_reaches_two"] += 1
        else:
            streak = 0
    return dict(counts)


class NoExecution:
    def __init__(self, remaining):
        self.remaining = remaining

    def execute(self, *args, **kwargs):
        raise AssertionError("Offline replay cannot execute a diagnostic tool")


def snapshot_read_probe(ledger, wire, registry, native, runtime, remaining, reason, *, proactive=False):
    """One isolated actual read of a selected recorded-snapshot action.

    Only the selected tool is called, never inspect cache keys or unchosen
    outputs. This is not a historical receipt or a model counterfactual.
    Do not append it to the reconstructed original evidence ledger.
    """
    from contextlib import redirect_stdout, redirect_stderr
    from io import StringIO
    from copy import deepcopy
    from native_treatment import ChargedNativeTools
    from native_cdea_acquisition import NativeCDEA, cdea_evidence_version
    from cdea_dependency_plan import dependency_plan
    from evidence_ledger import deployment_manifest
    from asrs_code_defect import app_binding
    from asrs_scheduling import observed_rows
    from performance_semantic_review import observed_context
    from cdea_actions import validated_arguments
    from observation_helpers import action_key
    tool,args=wire["tool"],wire["arguments"]
    assert tool in {"GetAppYAML","DescribeResource","GetServiceDependencies","GetErrorLogs","GetRecentLogs"}
    canonical=validated_arguments(tool,args,registry,ledger.namespace)
    assert canonical==args
    assert all(action_key(e["tool"],a)!=action_key(tool,args) for e in ledger.entries
               if (a:=validated_arguments(e["tool"],e["args"],registry,ledger.namespace)) is not None)
    # Drive the actual runtime recovery path on an isolated ledger fork.
    # The historical prefix must remain byte-identical. Do not run a second
    # tool: the next plan is inspected without executing any successor.
    frozen=deepcopy(ledger.entries)
    fork=deepcopy(ledger)
    version_before=cdea_evidence_version(fork,registry)
    tools=ChargedNativeTools(native.ToolExecutor(registry), min(remaining,1))
    planner=NativeCDEA(fork,tools,registry,runtime.component,runtime.component.load_rules())
    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        result=planner.advance(1) if proactive else planner.recover(reason,1)
    assert ledger.entries==frozen
    assert tools.calls<=1
    if not result or result.get("status")!="read":
        return {"tool":tool,"executed_calls":tools.calls,"runtime_selection_matches":False,
                "historical_ledger_unchanged":True}
    receipt=result["receipt"]
    raw=fork.raw(receipt["step"])
    status=receipt["status"]
    assert len(fork.entries)==len(frozen)+1 and fork.entries[:-1]==frozen
    assert receipt["step"]<0 and tools.calls==1
    same_action=result["action"]==wire
    # Reconstruct real post-read availability, never predicted slots.
    next_plan=dependency_plan(fork,registry,max(0,remaining-1))
    repeated_same=False
    if next_plan["wire"]:
        repeated_same=next_plan["wire"]==result["action"]
    assert not repeated_same
    assert (planner.advance(1) if proactive else planner.recover(reason,1)) is None
    assert tools.calls==1
    version_changed=cdea_evidence_version(fork,registry)!=version_before
    from cdea_comparison_inputs import comparison_inputs
    comparison=comparison_inputs(fork)
    new_comparison_input=bool(comparison and any(i["ref"]==receipt["step"] for a in comparison["applications"] for i in a["inputs"]))
    if not same_action:
        return {"tool":tool,"executed_calls":tools.calls,"runtime_selection_matches":False,
                "historical_ledger_unchanged":True,"actual_tool":result["action"]["tool"]}
    app=args.get("app_name") or args.get("service_name") or args.get("name")
    spec=deployment_manifest(raw,ledger.namespace,app) if tool=="GetAppYAML" and status=="observed" else None
    matched=bool(spec)
    template=(spec or {}).get("template")
    pod=template.get("spec") if isinstance(template,dict) else None
    containers=pod.get("containers") if isinstance(pod,dict) else None
    configuration=bool(isinstance(containers,list) and any(isinstance(c,dict) and
        isinstance(c.get("resources"),dict) and c["resources"] for c in containers))
    before={e["step"]:(e,raw) for e,raw in observed_rows(ledger)}
    ref=receipt["step"]
    after={e["step"]:(e,v) for e,v in observed_rows(fork)}
    parsed=observed_context(after,app,ledger.namespace)["observations"]
    return {"tool":tool,"executed_calls":tools.calls,"runtime_selection_matches":same_action,
            "historical_ledger_unchanged":True,"negative_receipt_appended":True,
            "observed_version_changed":version_changed,
            "new_receipt_visible_in_cross_channel_index":new_comparison_input,
            "next_dependency_action_available":bool(next_plan["wire"]),
            "next_dependency_deferred_actions":next_plan["deferred_actions"],
            "observed":status=="observed",
            "exact_deployment_manifest":matched,"resource_configuration_present":configuration,
            "previously_bound":app_binding(ledger,app)[0].verdict=="supported",
            "new_typed_optional_context":any(r["ref"]==ref for r in parsed),
            "same_raw_as_prior_observation":status=="observed" and any(v==raw for _,v in before.values())}


def model_prefix_audit(path, entries, rows, namespace, registry, runtime, native):
    """Use only receipt prefixes visible before each historical model action.

    Inspect exact diagnostic prompts (not auxiliary review calls). Compare
    action availability. Separately probe distinct selected snapshot reads,
    without feeding their returns into history. No model replay. Tool headroom is nominal.
    """
    from evidence_ledger import EvidenceLedger
    from native_cdea_acquisition import NativeCDEA, new_native_receipt
    from native_progress import NativeProgress
    from cdea_mechanism_context import local_evidence_view, local_evidence_prompt
    from native_semantic_acquisition import evidence_index, observed_signal_index, observed_signal_prompt
    from cdea import advice_decision
    from cdea_comparison_inputs import comparison_inputs,comparison_inputs_prompt
    from cdea_dependency_plan import dependency_plan
    from cdea_observation_goals import resource_comparison_goals

    trace = read(path / "trace.json")
    result = read(path / "result.json")
    events = read(path / "reviews.json")
    historical_advice=read(path/"advice.json")
    numbered = {a["model_call"] for e in events for a in e.get("review_attempts", [])
                if type(a.get("model_call")) is int}
    journal = [json.loads(line) for line in (path / "model.jsonl").read_text().splitlines() if line.strip()]
    diagnostics = [r for r in journal if r.get("request_kind") != "performance_semantic_shadow"
                   and r["round"] not in numbered]
    assert len(diagnostics) == len(trace["steps"])
    by_ref = {row["step"]: row for row in rows}
    state = SimpleNamespace(history=[])
    progress = NativeProgress()
    ledger = EvidenceLedger(namespace)
    counts = Counter()
    witnesses = []
    probes = {}
    early_probes = {}
    seen_native_refs=set()
    completed_source_refs=set()
    rules = runtime.component.load_rules()
    for step, model in zip(trace["steps"], diagnostics, strict=True):
        prompt = model["prompt"]
        assert sha256(prompt.encode()).hexdigest() == model["prompt_sha256"]
        if step.get("prompt") != prompt:
            # No assumed alignment when a runtime prompt differs.
            counts["trace_prompt_mismatch"] += 1
            break
        positive = {e["step"] for e in entries if 0 < e["step"] < step["step_id"]}
        automatic = json.loads(prompt.rsplit(MARKER, 1)[1]) if MARKER in prompt else []
        negative = set()
        for item in automatic:
            ref = item["ref"]
            row = by_ref[ref]
            assert ref < 0 and ref not in negative
            assert (item["tool"], item["arguments"], item["observation"]) == (
                row["tool"], row["arguments"], row["observation"])
            negative.add(ref)
        visible = positive | negative
        # The ledger is append-only. Require an exact initial prefix and
        # retain chronology, including auto reads after a held submission.
        prefix = entries[:len(visible)]
        if {e["step"] for e in prefix} != visible:
            counts["prefix_not_reconstructed"] += 1
            break
        assert ledger.entries == prefix[:len(ledger.entries)]
        for entry in prefix[len(ledger.entries):]:
            r = by_ref[entry["step"]]
            ledger.append(SimpleNamespace(step_id=r["step"], action_name=r["tool"],
                          action_input=r["arguments"], observation=r["observation"],
                          error=r["error"], action_type="tool"))
            assert ledger.entries[-1] == entry

        # At least one original diagnostic step follows this state. Do not
        # treat an inferred budget as verified charged executor accounting.
        remaining = max(0, result["settings"]["tools"] - len(prefix))
        planner = NativeCDEA(ledger, NoExecution(remaining), registry, runtime.component, rules)
        view = local_evidence_view(planner._evaluated_local(), ledger)
        has_mechanism = any(any(k in row["local_test_receipts"]["mechanism"] for k in
            ("support_refs", "counter_refs", "conflict_refs")) for row in view["hypotheses"])
        source_index = evidence_index(ledger)
        signal_index = observed_signal_index(ledger)
        signal_rows = signal_index["rows"] if signal_index else []
        quantitative = any("quantitative_observation" in r for r in signal_rows)
        counts["observed_signal_prefixes"] += bool(signal_rows)
        counts["quantitative_signal_prefixes"] += quantitative
        counts["signal_conflict_prefixes"] += bool(signal_index and signal_index["status"]=="conflicting_observations")
        counts["signal_index_chars"] += len(observed_signal_prompt(ledger))
        counts["signal_rows_omitted"] += signal_index.get("additional_rows",0) if signal_index else 0
        counts["verified_diagnostic_prefixes"] += 1
        counts["local_index_nonempty"] += bool(view["hypotheses"])
        counts["local_index_with_mechanism_refs"] += has_mechanism
        counts["source_index_nonempty"] += bool(source_index)
        rendered=local_evidence_prompt(view)
        counts["local_index_chars"] += len(rendered)
        counts["local_index_identity_only_suppressed"] += bool(view["hypotheses"] and not rendered)
        counts["local_index_rendered_prefixes"] += bool(rendered)
        observed_goals=resource_comparison_goals(ledger)
        counts["observed_resource_goal_prefixes"] += bool(observed_goals)
        counts["observed_multidimension_goal_prefixes"] += any(len(d)>1 for d in observed_goals.values())
        counts["local_index_omitted_hypotheses"] += view["additional_hypotheses_not_indexed"]
        is_submit = step.get("action_name") == "Submit"
        if is_submit:
            counts["submission_prefixes"] += 1
            counts["submission_with_local_mechanism_refs"] += has_mechanism
            counts["submission_with_source_index"] += bool(source_index)
            counts["submission_with_observed_signals"] += bool(signal_rows)
            counts["submission_with_quantitative_signals"] += quantitative
        cross= comparison_inputs(ledger)
        counts["cross_channel_prefixes"] += bool(cross)
        counts["cross_channel_chars"] += len(comparison_inputs_prompt(ledger))
        counts["submission_with_cross_channel_inputs"] += bool(is_submit and cross)
        if cross:
            counts["cross_channel_configuration_prefixes"] += any(
                i["source"]=="GetAppYAML" for a in cross["applications"] for i in a["inputs"])
        # Audit normal-path opportunities without activating them. No new
        # tool call, no future observations and no counterfactual trajectory.
        plan,_=planner._plan() if remaining else (None,0)
        material=planner._material_recovery_checks(plan[1]) if plan else []
        if not material and remaining:
            candidate=dependency_plan(ledger,registry,remaining)
            counts["normal_shadow_eligible_prefixes"] += bool(candidate["wire"])
            counts["normal_shadow_deferred_prefixes"] += bool(candidate["wire"] and candidate["deferred_actions"])
            if candidate["wire"]:
                counts["normal_shadow_selected:"+candidate["wire"]["tool"]] += 1
                counts["normal_shadow_priority:"+candidate["decision"]["goal_priority"]] += 1
        # Mirror the normal entry guard: a new positive native receipt
        # must actually be present and not previously consumed. The prior
        # ordinary plan has precedence even when it is not material.
        latest=ledger.entries[-1] if ledger.entries else None
        fresh=bool(latest and latest["step"]>0 and latest["status"]=="observed"
                   and latest["step"] not in seen_native_refs and new_native_receipt(ledger,registry))
        if latest and latest["step"]>0:
            seen_native_refs.add(latest["step"])
        from cdea_goal_disposition import goal_disposition
        counts.update(goal_disposition(ledger,registry,remaining,plan,fresh))
        if fresh and remaining:
            candidate=planner.proactive_dependency_plan(plan)
            if candidate is not None:
                counts["proactive_eligible_native_prefixes"] += 1
                counts["proactive_preempted_pure_discovery"] += planner.pure_discovery_plan(plan)
                counts["proactive_typed_comparison_goal"] += bool(candidate["comparison_goal"])
                key=json.dumps(candidate["wire"],sort_keys=True)
                if key not in early_probes:
                    early_probes[key]=snapshot_read_probe(ledger,candidate["wire"],registry,native,runtime,
                                                          remaining,None,proactive=True)
                    early_probes[key]["first_prefix_step"]=step["step_id"]
                    counts["isolated_proactive_snapshot_reads"] += early_probes[key]["executed_calls"]
                    for k,v in early_probes[key].items():
                        if type(v) is bool:
                            counts["proactive_probe:"+k] += v
        # A negative receipt can be the last action of an already completed
        # source batch. Require exact historical acquisition provenance;
        # do not invent a batch label for older traces. Audit opportunities
        # separately from the fresh-native entry, without executing a read.
        if latest and latest["step"]<0 and latest["tool"]=="GetSourceCode" and latest["status"]=="observed" and latest["step"] not in completed_source_refs:
            completed_source_refs.add(latest["step"])
            from performance_code_scope import ledger_source_scope
            from asrs_code_defect import app_binding
            app=latest["args"].get("app_name")
            scope=ledger_source_scope(ledger,app)
            if scope["status"]=="all_listed_sources_observed" and latest["step"] in scope["source_refs"]:
                counts["completed_source_batch_boundaries"] += 1
                record=next((r for r in historical_advice if (r.get("read") or {}).get("receipt")==latest),None)
                if record and record.get("acquisition_scope")=="semantic_comparison_input_not_causal_proof":
                    counts["completed_source_batch_provenance_verified"] += 1
                    if app_binding(ledger,app)[0].verdict=="supported":
                        offer=planner.proactive_dependency_plan(plan,target_app=app)
                        if offer is not None:
                            counts["completed_source_resource_complement_available"] += 1
                else:
                    counts["completed_source_batch_provenance_unavailable"] += 1
        reason = progress.update(state, ledger, registry)
        if reason:
            counts["detector_warning:" + reason] += 1
        if reason in {"repeated_receipt_reuse_without_new_evidence",
                      "extended_investigation_without_new_evidence",
                      "repeated_symptom_selection_without_new_evidence",
                      "repeated_failed_request_without_new_evidence"}:
            plan, _ = planner._plan() if remaining else (None, 0)
            checks = planner._material_recovery_checks(plan[1]) if plan else []
            decision = advice_decision(plan[0], checks, remaining, "cdea") if checks else {}
            counts["nominal_recovery_prefixes"] += 1
            counts["nominal_recovery_has_action"] += bool(decision.get("selected"))
            if reason == "repeated_receipt_reuse_without_new_evidence":
                counts["early_reuse_warning_prefixes"] += 1
                counts["early_reuse_has_nominal_action"] += bool(decision.get("selected"))
            from cdea_dependency_plan import dependency_plan
            fallback = dependency_plan(ledger, registry, remaining) if not decision.get("selected") else None
            if fallback is not None:
                counts["dependency_recovery_evaluated"] += 1
                counts["dependency_recovery_has_action"] += bool(fallback["wire"])
                counts["dependency_recovery_has_deferred"] += bool(fallback["deferred_actions"])
                counts["dependency_recovery_typed_comparison_goal"] += bool(fallback["comparison_goal"])
                if fallback["wire"]:
                    key=json.dumps(fallback["wire"],sort_keys=True)
                    if key not in probes:
                        probes[key]=snapshot_read_probe(ledger,fallback["wire"],registry,native,runtime,remaining,reason)
                        counts["isolated_snapshot_reads"] += probes[key]["executed_calls"]
                        for k,v in probes[key].items():
                            if type(v) is bool:
                                counts["snapshot_probe:"+k] += v
            witnesses.append({"step": step["step_id"], "warning": reason,
                "remaining_nominal_tools": remaining, "admitted_material_checks": len(checks),
                "nominal_selection_available": bool(decision.get("selected")),
                "dependency_selection_available": bool(fallback and fallback["wire"]),
                "dependency_selected_tool": fallback["wire"]["tool"] if fallback and fallback["wire"] else None,
                "dependency_deferred_actions": fallback["deferred_actions"] if fallback else 0,
                "local_mechanism_refs_present": has_mechanism})
        state.history.append(SimpleNamespace(action_type=step.get("action_type"),
            action_name=step.get("action_name"), action_input=step.get("action_input"),
            error=step.get("error")))
    counts["expected_diagnostic_prefixes"] = len(diagnostics)
    return {"counts": dict(counts), "warnings": witnesses, "isolated_snapshot_probes": list(probes.values()),
            "isolated_proactive_probes":list(early_probes.values())}


def replay(path, root, case, runtime, native):
    from evidence_ledger import EvidenceLedger
    from native_cdea_acquisition import NativeCDEA
    from cdea import advice_decision
    from cdea_mechanism_context import mechanism_pool, local_evidence_view, local_evidence_prompt
    entries, rows = verified_receipts(path)
    system, category, _ = case.split("/")
    metadata = read(root / "benchmark" / case / "metadata.json")
    namespace = str(metadata.get("namespace") or native.DEFAULT_NAMESPACE[system])
    registry = native.build_tool_registry(native.create_k8s_tools(str(root / "benchmark" / case),
        system=native.TOOL_SYSTEM[system], fault_category=category))
    ledger = EvidenceLedger(namespace)
    advice = read(path / "advice.json")
    by_ref = {}
    counts = Counter()
    for a in advice:
        d = a.get("decision")
        r = (a.get("read") or {}).get("receipt")
        if not d:
            continue
        counts["logged_decisions"] += 1
        if not r:
            counts["no_recorded_read_boundary"] += 1
            continue
        ref = r["step"]
        assert ref not in by_ref and ref < 0
        by_ref[ref] = a
    for e, row in zip(entries, rows, strict=True):
        a = by_ref.pop(e["step"], None)
        if a is not None:
            d = a["decision"]
            assert a["read"]["receipt"] == e
            counts["read_boundaries"] += 1
            if a.get("trigger") == "missing_independent_effect_channel":
                counts["special_effect_plan_not_replayed"] += 1
            else:
                planner = NativeCDEA(ledger, NoExecution(d["remaining_calls"]), registry,
                                     runtime.component, runtime.component.load_rules())
                view = local_evidence_view(planner._evaluated_local(), ledger)
                prompt = local_evidence_prompt(view)
                counts['local_view_prefixes'] += 1
                counts['local_view_nonempty'] += bool(view['hypotheses'])
                counts['local_view_multiple_hypotheses'] += len(view['hypotheses']) > 1
                counts['local_view_mechanism_refs'] += sum(bool(r['local_test_receipts']['mechanism'].get('support_refs') or r['local_test_receipts']['mechanism'].get('counter_refs') or r['local_test_receipts']['mechanism'].get('conflict_refs')) for r in view['hypotheses'])
                counts['local_view_chars'] += len(prompt)
                counts['local_view_omitted_hypotheses'] += view['additional_hypotheses_not_indexed']
                planned, _ = planner._plan()
                if planned is None:
                    counts["pool_not_reconstructed"] += 1
                else:
                    question, checks, _ = planned
                    if a.get("trigger") in {"selected_comparison_batch_continuation", "reused_comparison_receipt"}:
                        app = e["args"].get("app_name")
                        checks = [c for c in checks if c.role == "semantic_comparison_input"
                                  and c.arguments.get("app_name") == app]
                        available = {c.signature for c in checks}
                        checks = [c for c in checks if any(goal <= available and len(goal) <= d["remaining_calls"]
                                                          for _, goal in c.read_groups)]
                    if a.get("trigger") == "investigation_stall":
                        checks = planner._material_recovery_checks(checks)
                    if {c.signature for c in checks} != {p["signature"] for p in d["pool"]}:
                        counts["pool_not_reconstructed"] += 1
                    else:
                        old = advice_decision(question, checks, d["remaining_calls"], "cdea")
                        if old != d:
                            counts["old_decision_not_exact"] += 1
                        else:
                            counts["exact_old_decisions"] += 1
                            selected, reason = mechanism_pool(checks, d["remaining_calls"])
                            new = advice_decision(question, selected, d["remaining_calls"], "cdea")
                            counts[reason] += 1
                            counts["new_selection_changed" if old["selected"] != new["selected"]
                                   else "new_selection_unchanged"] += 1
                            counts["new_selection_missing"] += new["selected"] is None
        step = SimpleNamespace(step_id=row["step"], action_name=row["tool"],
                               action_input=row["arguments"], observation=row["observation"],
                               error=row["error"], action_type="tool")
        ledger.append(step)
        assert ledger.entries[-1] == e
    assert not by_ref
    assert counts["read_boundaries"] == counts["exact_old_decisions"] + counts["pool_not_reconstructed"] + counts["old_decision_not_exact"] + counts["special_effect_plan_not_replayed"]
    return {"policy": dict(counts), "context": request_audit(path, entries, rows),
            "model_prefix": model_prefix_audit(path, entries, rows, namespace, registry, runtime, native)}


def main(root, runs, out):
    sys.path.insert(0, str(root / "research/rca_evidence/runtime"))
    from adapters import engine
    from native_baseline import native_module
    plan = read(runs / "plan.json")
    result = []
    with engine(root) as runtime:
        native = native_module(root)
        for assignment in plan["assignments"]:
            case = assignment["case"]
            for arm in assignment["arms"]:
                if arm not in {"native_cdea", "native_cdea_asrs"}:
                    continue
                row = {"case": case, "arm": arm, **replay(runs / case / arm, root, case, runtime, native)}
                result.append(row)
                print(json.dumps({"fixed_prefix_replay": row}, sort_keys=True), flush=True)
    assert len(result) == 2 * len(plan["assignments"])
    totals = {}
    for arm in ("native_cdea", "native_cdea_asrs"):
        group = [r for r in result if r["arm"] == arm]
        totals[arm] = {}
        for key in ("policy", "context"):
            acc = Counter()
            for r in group:
                acc.update(r[key])
            for field in ("max_consecutive_reuse_actions", "max_automatic_block_chars"):
                if field in acc:
                    acc[field] = max(r[key].get(field, 0) for r in group)
            totals[arm][key] = dict(acc)
        model_counts = Counter()
        for r in group:
            model_counts.update(r["model_prefix"]["counts"])
        totals[arm]["model_prefix"] = dict(model_counts)
    report = {"scope": "fixed_historical_prefix_not_counterfactual_diagnosis",
              "runs": len(result), "new_model_requests": 0, "new_diagnostic_tool_calls": 0,
              "isolated_readonly_snapshot_calls":sum(r["model_prefix"]["counts"].get("isolated_snapshot_reads",0)+r["model_prefix"]["counts"].get("isolated_proactive_snapshot_reads",0) for r in result),
              "isolated_snapshot_probes_are_not_historical_receipts":True,
              "context_unit": "unicode_characters_not_tokens", "arms": totals, "rows": result}
    with out.open("x", encoding="utf-8") as f:
        json.dump(report, f, indent=2, sort_keys=True)
    print(json.dumps({"fixed_prefix_summary": totals}, sort_keys=True), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("root", "runs", "out"):
        p.add_argument("--" + k, type=Path, required=True)
    a = p.parse_args()
    try:
        main(a.root.resolve(), a.runs.resolve(), a.out.resolve())
    except Exception as exc:
        # Preserve private raw source/arguments from exception messages.
        import traceback
        traceback.print_tb(exc.__traceback__)
        sys.exit("Replay failed: " + type(exc).__name__)
