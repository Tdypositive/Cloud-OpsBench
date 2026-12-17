"""Offline matched prefixes, no labels, model calls or draft generation.

Run from the checkout with the native Agent dependencies installed:
python research/rca_evidence/audits/replay_link_context.py > replay.jsonl

The control disables only manifest route discovery. Both arms consume
the same reference tool observations. A gate probe uses a hypothetical
well-formed proposal without semantic review or another pending action.
"""
import ast
from contextlib import nullcontext, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "research/rca_evidence/runtime"), str(ROOT / "agents/cloudops_skill_agent")]
from runtime.core import StepRecord
from tools.cloudops import create_k8s_tools, build_tool_registry
from adaptive_intervention import layered_decide, run_ordinary_acquisition
from asrs_bounded import graded_decide
from asrs_snapshot import evaluate_snapshot_candidates
from cdea_link_context import link_context
from cdea_online_state import OnlineLedger
from cdea_prompt_context import render_cdea_context
from native_cdea_acquisition import NativeCDEA
from native_progress import NativeProgress
from native_treatment import ChargedNativeTools


def record(ref, tool, args, raw, error):
    return StepRecord(ref, "", "", action_type="tool", action_name=tool, action_input=args,
                      observation=raw, error=error)


def append(ledger, tool, args, raw, error=None):
    ref = min([0] + [entry["step"] for entry in ledger.entries]) - 1
    ledger.append(record(ref, tool, args, raw, error))


def native_step(ref, row):
    args = row.get("args")
    if args is None:
        wire = row["calling"].split("arguments=", 1)[1]
        args = ast.literal_eval(re.sub(r"([{,]\s*)(\w+)\s*:", r"\1'\2':", wire))
    raw = row["output"]
    if raw is not None and not isinstance(raw, str):
        raw = json.dumps(raw, ensure_ascii=False)
    return record(ref, row["tool_name"], {k:v for k,v in args.items() if v is not None},
                  raw, row.get("error"))


def replay(rows, registry, namespace, enabled, *, observe=None):
    def dispatch(tool, args):
        with redirect_stdout(StringIO()):
            raw = registry[tool]._run(**args)
        return dict(observation=raw if isinstance(raw, str) else json.dumps(raw), error=None)

    ledger = OnlineLedger(namespace)
    engine = NativeCDEA(ledger, ChargedNativeTools(SimpleNamespace(execute=dispatch), 200), registry, None, {})
    progress = NativeProgress()
    previous = None
    history, frames = [], []
    control = nullcontext() if enabled else patch("cdea_manifest_route.discovery", return_value=None)
    named = nullcontext() if enabled else patch("cdea_manifest_route.finish_named", return_value=None)
    with control, named, patch.dict(sys.modules, {"shared_gap_loop": SimpleNamespace(append_observation=append)}):
        for ref, row in enumerate(rows, 1):
            step = native_step(ref, row)
            history.append(step)
            ledger.append(step)
            ledger.update_semantics([])
            previous = layered_decide(ledger, history, previous_intervention=previous)
            run_ordinary_acquisition(engine, history, 200, previous)
            progress.question_guidance(ref, engine)
            view = ledger.project(engine, 200, progress.stalled_questions(), request_step=ref+1)
            prompt = render_cdea_context(ledger, engine)
            frames.append(dict(prefix=ref, mode=previous["mode"], context=link_context(ledger),
                               displayed_refs=[int(x) for x in re.findall(r'"receipt":(-\d+)\b', prompt)],
                               visible_candidates=[h for h in ledger.state["H"] if h in prompt+view]))
    if observe is not None:
        observe(ledger)
    probes = {}
    for identity in frames[-1]["context"]["findings"]:
        cause, target = identity.split("@", 1)
        proposal = dict(root_cause=cause, fault_object=target)
        current = evaluate_snapshot_candidates(ledger, [proposal], None, {}, observable=True)
        probe = graded_decide(current, proposed=identity, format_valid=True, observable=True)
        probes[identity] = probe["decision"]
    reads = [dict(tool=e["tool"], args=e["args"], ref=e["step"], status=e["status"],
                  chars=len(ledger.raw(e["step"]) or "")) for e in ledger.entries if e["step"] < 0]
    return dict(frames=frames, reads=reads, gate_probes=probes, verdicts=ledger.state["V"])


def main():
    system = "boutique"
    for family in ("service", "runtime", "scheduling", "performance"):
        root = ROOT / "golden-trajectory" / system / family
        paths = sorted(root.glob("*/path1.json"), key=lambda p: int(p.parent.name))
        if not paths:
            raise FileNotFoundError(root)
        for path in paths:
            rows = json.loads(path.read_text(encoding="utf-8"))["diagnostic_trace"]
            directory = ROOT / "benchmark" / system / family / path.parent.name
            result = dict(case=f"{family}/{path.parent.name}")
            for arm in ("control", "treatment"):
                registry = build_tool_registry(create_k8s_tools(str(directory), system=system, fault_category=family))
                result[arm] = replay(rows, registry, system, arm == "treatment")
            print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
