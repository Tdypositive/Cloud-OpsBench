"""Exposed histories only. Freeze all action sets before any process evaluation."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

from object_trajectory import REPO, stage, read, need
from evidence_questions97 import inventory, priority, expected, tokens, usable
from semantic_fact_proposals import parse_protocol
from observation_helpers import named, response_status
from cdea_actions import validated_arguments

sys.path.insert(0, str(REPO/"agents/cloudops_skill_agent"))
from tools.snapshot import normalize_resource_type as kind
from tools.cloudops import create_k8s_tools, build_tool_registry

TARGETS = ("name", "app_name", "service_name", "node_name")
from inventory97 import inventory as coverage
from controls97 import prepare, score_controls


def focus(steps, ns):
    names, cues = set(), set()
    for s in steps:
        if not usable(s):
            continue
        a = s["action_input"] or {}
        if a.get("namespace", ns) != ns:
            continue
        names.update(a[k] for k in TARGETS if isinstance(a.get(k), str) and a[k])
        if s["action_name"] in ("GetErrorLogs", "GetAlerts"):
            cues.update(tokens(s["observation"]))
    return names, cues


def hints(steps, ns, causes):
    out = Counter(symptom_attempts=0)
    prior = set()
    for s in steps:
        a, text = s.get("action_input") or {}, s.get("thought") or ""
        if s["action_type"] == "tool":
            out["tools"] += 1
            labels = {a[k] for k in TARGETS if isinstance(a.get(k), str) and a[k]}
            out["named"] += bool(labels)
            out["previous_literal"] += bool(labels) and labels <= prior
            out["reason_field"] += bool(text.strip())
            out["mechanism_literal"] += bool(tokens(text).intersection(causes))
            out["structured_proposal"] += parse_protocol(text)[0] == "submitted"
            if usable(s) and a.get("namespace", ns) == ns:
                prior.update(tokens(s["observation"]))
        elif s.get("action_name") == "SelectSymptom":
            out["symptom_attempts"] += 1
            out["symptom"] += not s.get("error")
        elif s.get("action_name") == "ReviewSubmission":
            out["review"] += 1
    return out


def eligible(steps, ns, reg):
    """First eligible table per kind. No future step or response enters the policy."""
    used, tried = set(), set()
    for i, step in enumerate(steps):
        a = step.get("action_input") or {}
        if step.get("action_name") == "DescribeResource" and a.get("namespace") == ns:
            tried.add((kind(a.get("resource_type")), a.get("name")))
        event = inventory(step, ns, kind)
        if not event or event[0] in used:
            continue
        resource, states = event
        args = {}
        for name in states:
            params = dict(namespace=ns, name=name, resource_type=resource)
            if ((resource, name) not in tried and
                    validated_arguments("DescribeResource", params, reg, ns) is not None):
                args[name] = params
        if not args:
            continue
        used.add(resource)
        names, cues = focus(steps[:i], ns)
        choices = priority({n: states[n] for n in args}, names | cues)
        yield i, resource, args, choices


def snapshot(reg, tool, params):
    try:
        return str(reg[tool]._run(**params))
    except (KeyError, ValueError, TypeError):
        return None


def collect(records):
    from runtime.contracts import root_cause_list_str
    causes = set(re.findall(r"(?m)^- ([a-z_0-9]+) ", root_cause_list_str))
    need(bool(causes), "cause catalog missing")
    stats = defaultdict(Counter)
    events = []
    for idx, (file, case, n, _, _, binding) in enumerate(records):
        trace = read(file)
        steps = trace["steps"][:n-1]
        ns = trace["metadata"]["namespace"]
        stats["traces_by_family"][case[0]] += 1
        stats["binding"][binding] += 1
        signals = hints(steps, ns, causes)
        if file.parent.name == "original":
            stats["original_path_only"].update(signals)
            stats["original_path_only"]["n"] += 1
        stats["steps"].update(signals)
        stats["traces"].update(k for k,v in signals.items() if v)
        tools = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]), fault_category=case[0]))
        for i, resource, args, choices in eligible(steps, ns, tools):
            # Revalidate source and every earlier tool response against current snapshot.
            prefix = [s for s in steps[:i+1] if s["action_type"] == "tool"]
            if binding != "exact_receipt" or any(s.get("error") or
                    snapshot(tools, s["action_name"], s["action_input"]) != s["observation"] for s in prefix):
                stats["excluded_by_kind"][resource] += 1
                continue
            events.append((idx, case, resource, prefix, args, choices, steps[i+1:]))
    return stats, events


def evaluate(events, offers):
    from evaluation import load_process_annotation, agent_trajectory, evaluate_trajectory
    totals = defaultdict(Counter)
    cases = set()
    rows = []
    for idx, case, resource, prefix, args, choices, tail in events:
        cases.add(case)
        ann = load_process_annotation(REPO/"process-label/boutique"/case[0], case[1])
        def established(steps):
            r = evaluate_trajectory(ann, agent_trajectory({"steps": steps}))
            return set(r.established_ids) - set(r.manual_review_milestones)
        before = established(prefix)
        tools = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]), fault_category=case[0]))
        valid, hits, gains = set(), set(), {}
        for name, params in args.items():
            raw = snapshot(tools, "DescribeResource", params)
            if response_status(raw) != "observed" or not named(raw, params["namespace"], name):
                continue
            valid.add(name)
            action = dict(action_type="tool", action_name="DescribeResource", action_input=params,
                          observation=raw)
            gains[name] = established(prefix + [action]) - before
            if gains[name]:
                hits.add(name)
        next_read = next((s for s in tail if s["action_type"] == "tool"), None)
        def object_read(s):
            a = s.get("action_input") or {}
            if (s.get("action_name") == "DescribeResource" and
                    kind(a.get("resource_type")) == resource and
                    a.get("namespace") == prefix[-1]["action_input"]["namespace"]):
                return a.get("name")
        native = bool(next_read and usable(next_read) and established(prefix+[next_read])-before)
        historical = {object_read(s) for s in tail if usable(s)}
        immediate = {object_read(next_read)} if next_read and usable(next_read) else set()
        later = established(prefix+[s for s in tail if usable(s)])
        new_facts = {name for name in hits if gains[name] - later}
        fresh = bool(hits - historical)
        wire = offers.get((idx,prefix[-1]["step_id"]))
        v3 = Counter()
        if wire:
            tool, params = wire["tool"], wire["arguments"]
            raw = snapshot(tools, tool, params)
            v3["v3_offers"] = 1
            if response_status(raw) == "observed":
                v3["v3_observed"] = 1
                action = dict(action_type="tool", action_name=tool, action_input=params, observation=raw)
                delta = established(prefix+[action])-before
                v3["v3_increment"] = int(bool(delta))
                v3["v3_extra"] = int(bool(delta-later))
        for key in ("all", resource, "family_"+case[0]):
            t = totals[key]
            t.update(v3)
            proposed = choices["selective"]
            if len(proposed) == 1:
                t.update(unique=1, same_next=int(bool(proposed & immediate)),
                         same_later=int(bool(proposed & historical)),
                         novel=int(bool(proposed & new_facts)))
            t.update(windows=1, options=len(args), returned=len(valid), positive_options=len(hits),
                     with_hit=int(bool(hits)), new_object=int(fresh), historical_next_hit=int(native),
                     historical_next_present=int(bool(next_read)), multiple=int(len(args)>1))
            for method, group in choices.items():
                t[method+"_reads"] += bool(group)
                t[method+"_hit"] += expected(group, hits)
                t[method+"_tie"] += len(group)>1
                if method in {"selective", "shortage_only"} and group:
                    t[method+"_next_same"] += expected(group, immediate)
                    t[method+"_later_same"] += expected(group, historical)
                    t[method+"_new_milestone"] += expected(group, new_facts)
                    t[method+"_native_gain"] += native
                    t[method+"_only_probe"] += expected(group, hits) if not native else 0
                    t[method+"_only_native"] += (1-expected(group,hits)) if native else 0
        rows.append(dict(trace=idx+1, kind=resource, at=prefix[-1]["step_id"], options=len(args),
                         returned=len(valid), positive=len(hits), historical_next_hit=native,
                         direct_overlap=len(choices["selective"] & immediate),
                         future_overlap=len(choices["selective"] & historical),
                         extra_milestone=len(choices["selective"] & new_facts),
                         arms={k:[len(g),len(g & hits)] for k,g in choices.items()}))
    return dict(cases=len(cases), traces=len({e[0] for e in events}),
                totals={k:{j:round(float(v),5) if not isinstance(v,int) else v for j,v in t.items()}
                        for k,t in totals.items()}, rows=rows)


def main():
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        _, records = stage(Path(d))
        need(len(records)==139, "Changed development sample")
        stats, events = collect(records)
        offers, modules = coverage(records)
        controls = prepare()
        frozen = [(i,r,p[-1]["step_id"],list(sorted(args)),{k:sorted(v) for k,v in ch.items()})
                  for i,c,r,p,args,ch,_ in events]
        # Both ranking inputs and fixed control interventions are sealed before scoring.
        plans = [(cat, case, sorted(literal), sorted(targets),
                  [(step["action_name"], step["action_input"]) for step in queries])
                 for cat, case, _, literal, targets, queries in controls]
        signature = sha256(json.dumps([frozen, sorted(offers.items()), plans],sort_keys=True).encode()).hexdigest()
        result = evaluate(events, offers)
        result.update(signals=stats, inventory=modules, controls=score_controls(controls), frozen_choices=signature, historical_cases=len({r[1] for r in records}))
    return result


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, indent=2))
