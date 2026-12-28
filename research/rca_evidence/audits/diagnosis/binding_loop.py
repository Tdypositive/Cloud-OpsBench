"""Closed-loop development replay with fixed native actions and no model service."""
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json

from adapters import REPO, engine
from binding_probe import wrap, binding_choices
from binding_path import shadow
from native_cdea_acquisition import new_native_receipt
import selection_dispatch as dispatch
from question_routing import histories, restore, locate, signature
from question_delivery import replay, key, receipts
import adaptive_intervention as control
from semantic_fact_shadow import SemanticShadow


def differences(base, result, counts):
    gained, lost = set(), set()
    for h in base.keys() | result.keys():
        for axis in "BMLX":
            x = base.get(h, {}).get(axis, "absent")
            y = result.get(h, {}).get(axis, "absent")
            if x != y:
                counts[axis+"_"+x+"_to_"+y] += 1
                if axis == "B":
                    if y == "supported":
                        gained.add(h.partition("@")[2])
                    if x == "supported":
                        lost.add(h.partition("@")[2])
    counts["object_gains"] += len(gained)
    counts["object_losses"] += len(lost)


def compare(base, probe, counts):
    events, calls, values = probe
    original = base[1]
    counts["changed_sequence"] += calls != original
    counts["changed_final"] += values != base[2]
    counts["calls"] += len(calls)
    counts["baseline_calls"] += len(original)
    counts["interventions"] += len(events)
    counts["affected_traces"] += bool(events)
    added, removed = Counter(calls)-Counter(original), Counter(original)-Counter(calls)
    counts["removed"] += sum(removed.values())
    counts["added"] += sum(added.values())
    for e in events:
        assert e["status"] == "read"
        receipt = e["read"]["receipt"]
        counts["probe_"+receipt["tool"]] += 1
        assert e["observation_contract"]["basis_status"] == "observed_before_action"
        effect = e["actual_diagnostic_effect"]
        confirmed = {x["candidate"] for x in effect["effect"]["attributed"]
                     if x["condition"] == "B" and x["after"] == "supported"}
        counts["bound"] += any(x["candidate"] in confirmed for x in effect["declared_candidate_matches"])
        k = signature((0,receipt["tool"],receipt["args"],receipt["observation_sha256"]))
        counts["additional_not_shifted"] += added[k] > 0
        if added[k]:
            added[k] -= 1
    counts["other_added"] += sum(added.values())
    differences(base[2], values, counts)


def cohort(stats):
    selected = []
    cases = set()
    with TemporaryDirectory() as folder, engine(REPO) as rt:
        from tools.cloudops import build_tool_registry, create_k8s_tools
        root = Path(folder)
        restore(root, include=lambda p:p.name in {"trace.json","model.jsonl","plan.json"})
        rules = rt.component.load_rules()
        ordinary = dispatch.run_ordinary_acquisition
        for path, ns, steps in histories(root, Counter(), include_path=True):
            case = locate(path)
            if not case:
                continue
            cases.add(case)
            seen = set()
            def screen(agent, history, remaining, decision):
                ledger = agent.ledger
                n = len(ledger.entries)
                result = ordinary(agent,history,remaining,decision)
                if len(ledger.entries) != n or decision["mode"] == "yield":
                    return result
                e = ledger.entries[-1]
                if not e["args"].get("app_name") or e["step"] != history[-1].step_id:
                    return result
                row = dict(progress=[],ordinary=True,offered=set(),tested=[])
                shadow(agent,row,seen,Counter())
                if row["tested"]:
                    reason = ("ordinary_return" if result is not None else
                              "not_fresh" if not new_native_receipt(ledger,agent.registry) else
                              "ineligible" if not binding_choices(ledger,agent.registry,history[-1])
                              else "admitted")
                    stats["screen"][reason+"_"+e["tool"]] += 1
                return result
            def run(arm):
                registry = build_tool_registry(create_k8s_tools(
                    str(REPO/"benchmark/boutique"/case[0]/case[1]), system="boutique", fault_category=case[0]))
                events = []
                hook = screen if arm == "base" else wrap(ordinary, events, arm == "reverse")
                with patch.object(dispatch, "run_ordinary_acquisition", hook):
                    rows, values = dispatch.replay(ns, steps, registry, rt, rules, stats, arm)
                return events, list(map(signature, rows)), values
            base, forward, reverse = run("base"), run("forward"), run("reverse")
            for name, trial in (("primary",forward), ("alternate",reverse)):
                compare(base, trial, stats[name])
            stats["cohort"]["traces"] += 1
            stats["cohort"]["tie_final_diff"] += forward[2] != reverse[2]
            if seen or forward[0] or reverse[0]:
                journal = [json.loads(s) for s in path.with_name("model.jsonl").read_text().splitlines()]
                selected.append(("boutique/"+"/".join(case),journal))
    stats["cohort"].update(cases=len(cases), selected=len(selected),
                           selected_cases=len({c for c,j in selected}))
    assert stats["base"]["reads"] == 213 and stats["base"]["prefixes"] == 542
    assert len(cases) == 81 and stats["cohort"]["traces"] == 107
    return selected


def native(case, journal, arm):
    events, frames = [], []
    capture = SemanticShadow.capture
    ordinary = control.run_ordinary_acquisition
    hook = ordinary if arm == "base" else wrap(ordinary, events, arm == "reverse")
    def observe(self, step_id, prompt, ledger, *args, **kwargs):
        capture(self, step_id, prompt, ledger, *args, **kwargs)
        frames.append((ledger.state["V"], len(events)))
    with patch.object(control,"run_ordinary_acquisition",hook), patch.object(SemanticShadow,"capture",observe):
        prompts = replay(case,journal,True)
    assert len(prompts) == len(frames)
    seen, rows = set(), []
    checked = 0
    for prompt, (_, count) in zip(prompts, frames, strict=True):
        displayed = receipts(prompt)
        for e in events[checked:count]:
            receipt = e["read"]["receipt"]
            assert any(r["ref"] == receipt["step"] and
                       key(r) == signature((0,receipt["tool"],receipt["args"],receipt["observation_sha256"]))
                       for r in displayed)
        checked = count
        for r in displayed:
            if r["ref"] not in seen:
                rows.append(key(r))
                seen.add(r["ref"])
    assert checked == len(events)
    return (events,rows,frames[-1][0]),prompts


def main():
    stats = defaultdict(Counter)
    selected = cohort(stats)
    for name in ("cohort","screen","primary","alternate"):
        print("LOOP",name,json.dumps(stats[name],sort_keys=True),flush=True)
    for case, journal in selected:
        base, before = native(case,journal,"base")
        for arm in ("forward","reverse"):
            current, after = native(case,journal,arm)
            counts = stats["native_"+arm]
            compare(base,current,counts)
            counts["requests"] += len(before)
            counts["changed_requests"] += sum(x!=y for x,y in zip(before,after,strict=True))
            counts["prompt_before"] += sum(len(p.encode()) for p in before)
            counts["prompt_after"] += sum(len(p.encode()) for p in after)
    for name in ("native_forward","native_reverse"):
        print("LOOP",name,json.dumps(stats[name],sort_keys=True))


if __name__ == "__main__":
    main()
