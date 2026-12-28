"""Paired ordinary acquisition on fixed native histories. No model or labels."""
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json

import selection_dispatch as dispatch
import cdea_diagnostic_goals as goals
from adapters import REPO, engine
from knowledge_path_audit import histories, restore
from score_frozen_gates import locate


def signature(row):
    return json.dumps(row[1:], sort_keys=True)


def run_arm(ns, steps, registry, rt, rules, stats, arm):
    ordinary = dispatch.run_ordinary_acquisition
    plan = goals.diagnostic_question_plan
    batches = []
    selected = []
    timeline = []
    observations = []

    def route(*args, **kwargs):
        if arm == "off":
            return None
        answer = plan(*args, **kwargs)
        if answer:
            selected.append(answer[0])
        return answer

    def observe(agent, history, *args, **kwargs):
        ledger = agent.ledger
        start = len(ledger.actions)
        begin = len(selected)
        result = ordinary(agent, history, *args, **kwargs)
        effects = [a["effect"]["outcome"] for a in ledger.actions[start:]]
        timeline.append((json.dumps(ledger.state["V"], sort_keys=True),
                         args[-1].get("reason"), len(ledger.state["V"])))
        for step, entry in zip(ledger.steps[start:], ledger.entries[start:], strict=True):
            observations.append((entry["status"], len((step.observation or "").encode())))
        batches.append((history[-1].step_id, selected[begin:], effects))
        return result

    with patch.object(goals, "diagnostic_question_plan", route), \
         patch.object(dispatch, "run_ordinary_acquisition", observe):
        reads, verdicts = dispatch.replay(ns, steps, registry, rt, rules, stats, arm)
    assert sum(len(b[2]) for b in batches) == len(reads)
    result = []
    i = 0
    for _, questions, effects in batches:
        group = reads[i:i+len(effects)]
        i += len(effects)
        result.append((group, questions, effects))
        if questions:
            name = "+".join(sorted(set(questions)))
            stats["routed_steps"][name] += 1
            stats["routed_reads"][name] += len(group)
            stats["routed_effects_" + name].update(effects)
    assert len(reads) == len(observations)
    stats[arm]["response_bytes"] += sum(n for _, n in observations)
    return result, reads, verdicts, timeline, observations


def inspect_changes(on, off, steps, stats):
    from hashlib import sha256
    from evidence_ledger import action_key
    native = [step for step in steps if step["action_type"] == "tool"]
    assert len(native) == len(on[3]) == len(off[3])
    for a, b in zip(on[3], off[3]):
        stats["during"]["V_diff"] += a[0] != b[0]
        stats["during"]["both_empty"] += a[2] == b[2] == 0
        stats["during"]["steps"] += 1
        if a[1] != b[1]:
            stats["reason_off_to_on"][str(b[1])+" -> "+str(a[1])] += 1
    for name, arm, other in (("off", off, on), ("on", on, off)):
        common = Counter(map(signature, other[1]))
        idx = 0
        for pos, (group, _, effects) in enumerate(arm[0]):
            for row, effect in zip(group, effects, strict=True):
                status, size = arm[4][idx]
                idx += 1
                key = signature(row)
                if common[key]:
                    common[key] -= 1
                    continue
                _, tool, params, digest = row
                later = [s for s in native[pos+1:] if s["action_name"] == tool]
                same = [s for s in later if action_key(tool, s["action_input"] or {}) ==
                        action_key(tool, params)]
                identical = any(sha256((s["observation"] or "").encode()).hexdigest() == digest
                                for s in same)
                detail = stats[name+"_unique_"+tool]
                detail[status] += 1
                detail[effect] += 1
                detail["bytes"] += size
                detail["later_same_action"] += bool(same)
                detail["later_same_response_and_action"] += identical
                detail["later_same_tool"] += bool(later)


def compare(on, off, stats, steps):
    before, after = off[2], on[2]
    delta = stats["paired"]
    changed = on[1] != off[1]
    if changed:
        inspect_changes(on, off, steps, stats)
        stats["read_delta_on_minus_off"][len(on[1])-len(off[1])] += 1
    delta["sequence_changed"] += changed
    delta["V_changed"] += before != after
    delta["V_changed_without_sequence"] += before != after and not changed
    for h in before.keys() | after.keys():
        for axis in "BMLX":
            a = before.get(h, {}).get(axis, "absent")
            b = after.get(h, {}).get(axis, "absent")
            if a != b:
                stats["off_to_on"][f"{axis}_{a}_to_{b}"] += 1
    x, y = (Counter(map(signature, arm[1])) for arm in (on, off))
    delta["timing_or_order_only"] += changed and x == y
    delta["on_only_reads"] += sum((x-y).values())
    delta["off_only_reads"] += sum((y-x).values())
    for name, distinct in (("on", x-y), ("off", y-x)):
        for key, count in distinct.items():
            stats[name+"_distinct_tools"][json.loads(key)[0]] += count
    first = True
    for (a, questions, ae), (b, _, be) in zip(on[0], off[0], strict=True):
        if a == b:
            continue
        kind = "added" if not b else "removed" if not a else "replaced_or_extended"
        stats["step_delta"][kind] += 1
        if first:
            first = False
            family = "+".join(sorted(set(questions))) or "other"
            stats["first"][family + "/" + kind] += 1
            stats["first_on_effects"].update(ae)
            stats["first_off_effects"].update(be)
    assert changed == (not first)
    return changed, before != after


def main():
    with TemporaryDirectory() as folder, engine(REPO) as rt:
        from tools.cloudops import build_tool_registry, create_k8s_tools
        root = Path(folder)
        restore(root, include=lambda p: p.name in {"trace.json", "model.jsonl", "plan.json"})
        rules = rt.component.load_rules()
        stats = defaultdict(Counter)
        cases, seq, verdict = set(), set(), set()
        for path, ns, steps in histories(root, stats["archive"], include_path=True):
            case = locate(path)
            if case is None:
                stats["paired"]["unlinked"] += 1
                continue
            cases.add(case)
            stats["paired"]["traces"] += 1
            def run(arm):
                reg = build_tool_registry(create_k8s_tools(
                    str(REPO/"benchmark/boutique"/case[0]/case[1]),
                    system="boutique", fault_category=case[0]))
                return run_arm(ns, steps, reg, rt, rules, stats, arm)
            changed, different = compare(run("on"), run("off"), stats, steps)
            if changed:
                seq.add(case)
            if different:
                verdict.add(case)
        stats["paired"].update(cases=len(cases), sequence_cases=len(seq), verdict_cases=len(verdict))
        for key, counts in sorted(stats.items()):
            print("ROUTE", key, json.dumps(counts, sort_keys=True))
        assert stats["on"]["prefixes"] == stats["off"]["prefixes"] == 542
        assert stats["on"]["reads"] == 213 and len(cases) == 81
        assert stats["paired"]["traces"] == 107
        assert not stats["paired"]["V_changed_without_sequence"]
        assert stats["on"]["reads"] - stats["off"]["reads"] == (
            stats["paired"]["on_only_reads"] - stats["paired"]["off_only_reads"])


if __name__ == "__main__":
    main()
