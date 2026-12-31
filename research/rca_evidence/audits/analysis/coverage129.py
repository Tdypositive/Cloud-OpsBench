"""Stage 129. One bounded sentence on existing v3 coverage prompts. No model or tool execution."""
from collections import Counter
from copy import deepcopy
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from traceback import extract_tb

import use127 as u
import offers124 as prev
import scope126 as protocol
from cdea_gap_guidance import MARKER, render
from cdea_workload_checks import EMPTY
from observation_helpers import inventory

require = u.require
NOTE = "The listed Pods alone cannot establish that every expected workload has a ready replica."
DELTA = "\n" + NOTE
END = protocol.REMINDER


def visible(body, x):
    """Require a unique full action+receipt in a numbered step, not a matching token in prose."""
    marker = "\nStep %d\n" % x.step_id
    if body.count(marker) != 1:
        return False
    part = re.split(r"\n\n(?:Step \d+\n|## Current Case\n)", body.split(marker)[1], maxsplit=1)
    suffix = (f"\nAction: {x.action_name}\nAction Input: {x.action_input}\n"
              f"Observation: {x.observation}")
    block = "\n" + part[0]
    return len(part) == 2 and block.endswith(suffix) and block.count("\nAction: ") == 1


def target(packet):
    if not packet or packet.get("goals") != ["coverage"]:
        return False
    check = packet.get("check") or {}
    a = check.get("arguments") or {}
    return (check.get("tool") == "GetResources" and protocol.name(a.get("namespace"))
            and a == dict(resource_type="deployments", namespace=a["namespace"]))


def compose(prompt, packet, history, enabled=True):
    # Only pass the already-selected packet and earlier steps. No current output, case or score.
    if not enabled or not target(packet) or packet.get("other_open_goals") != []:
        return prompt
    if (prompt.count(MARKER) != 1 or prompt.count(END) != 1 or NOTE in prompt
            or not prompt.endswith(render(packet) + END)):
        return prompt
    check, refs = packet["check"], packet["refs"]
    basis, ns = check["basis"], check["arguments"]["namespace"]
    if (type(basis) is not int or basis not in refs or len(refs) < 2
            or any(type(n) is not int or n <= 0 for n in refs) or len(set(refs)) != len(refs)):
        return prompt
    body = prompt.removesuffix(END)
    for n in refs:
        items = [x for x in history if x.step_id == n]
        if len(items) != 1:
            return prompt
        x = items[0]
        if (x.action_type != "tool" or x.error or not visible(body, x)
                or x.status != "observed" or x.action_input.get("namespace", ns) != ns):
            return prompt
        a = x.action_input
        if n != basis:
            if x.action_name != "GetAlerts" or x.observation.strip() != EMPTY:
                return prompt
            continue
        if (x.action_name != "GetResources" or a.get("resource_type") not in ("pods", "pod")
                or a.get("namespace") != ns or set(a) - {"resource_type", "namespace", "show_labels", "output_wide"}
                or any(type(a.get(k, False)) is not bool for k in ("show_labels", "output_wide"))):
            return prompt
        pods = inventory(x.observation)
        if (not pods or len(pods) != len(x.observation.strip().splitlines()) - 1
                or any(p["status"] != "Running" or not p["ready"] or p["ready"] != p["expected"]
                       or p["restarts"] for p in pods.values())):
            return prompt
    return protocol.add_reminder(body + DELTA, True)


def diff(prompt, packet, history, counts):
    original = deepcopy((packet, history))
    alt = compose(prompt, packet, history)
    require(prompt == compose(prompt, packet, history, False), "disabled")
    require((packet, history) == original, "mutated history or recommendation")
    counts["requests"] += 1
    counts["coverage"] += bool(target(packet))
    if alt != prompt:
        require(target(packet) and alt == prompt.removesuffix(END) + DELTA + END, "non-local diff")
        require(alt.count(NOTE) == 1 and compose(alt, packet, history) == alt, "duplicate")
        counts["changed"] += 1
        counts["added_chars"] += len(alt)-len(prompt)
    else:
        counts["unchanged"] += 1
        counts["missed_coverage"] += bool(target(packet))
    return len(alt)-len(prompt)


def event(x, status):
    return NS(**{k: getattr(x, k) for k in ("step_id", "action_type", "action_name",
                                           "action_input", "observation", "error")}, status=status)


def recorded(rows):
    counts, changes, scores, quiet = Counter(), [], {}, []
    for tr in rows:
        arm = tr["arm"]
        packets = {e["request"]: e["packet"] for e in tr.get("advice", [])}
        statuses = {g["step"]: g["receipt"] for g in tr.get("gap", [])}
        history = []
        for s in tr["steps"]:
            n, p = s["step_id"], s["prompt"]
            packet = packets.get(n)
            require(bool(packet) == (MARKER in p) and render(packet) in p, "119 packet delivery")
            extra = diff(p, packet, history, counts)
            counts[arm] += 1
            counts["other_packets"] += bool(packet and not target(packet))
            counts["automatic_inputs"] += "## CDEA supplemental tool receipts" in p
            if extra:
                require(arm == "native_cdea", "baseline changed")
                changes.append(dict(case=tr["case"], repeat=tr["round"], step=n, refs=packet["refs"],
                                    added_chars=extra, original_action=s["action_name"],
                                    resource=(s["action_input"] or {}).get("resource_type"),
                                    original_new_milestones=s["score"]["add"],
                                    later_list=[t["step_id"] for t in tr["steps"][n:] if
                                                t["action_name"] == "GetResources" and
                                                t["action_input"].get("resource_type") == "deployments"]))
            if s["action_type"] == "tool":
                history.append(event(NS(**s), statuses.get(n)))
        if tr["case"].split("/")[1] == "admission":
            # Join the human-reviewed branch point AFTER diffing all requests.
            first, second = tr["steps"][:2]
            start = second["prompt"].split("\nStep 1\n", 1)[1]
            thought = start.split("\nAction: ", 1)[0]
            require(thought.startswith("Thought: ") and second["prompt"].count(thought) == 1, "thought boundary")
            quiet.append((first["prompt"], first["observation"], second["prompt"],
                          second["prompt"].replace(thought, ""), MARKER in second["prompt"]))
            scores[arm + "_" + str(tr["round"])] = dict(step2=second["action_name"],
                    resource=second["action_input"].get("resource_type"),
                    list_steps=[x["step_id"] for x in tr["steps"] if x["action_name"] == "GetResources"
                                and x["action_input"].get("resource_type") == "deployments"])
    require(len(quiet) == 4 and not any(r[-1] for r in quiet), "admission histories")
    diversity = [len(set(x)) for x in zip(*quiet)]
    require(diversity == [1, 1, 4, 1, 1], "admission prompt difference")
    require(counts["requests"] == 161 and counts["changed"] == counts["coverage"] == 3, "119 population")
    return dict(counts=counts, changes=changes, admission=scores, timing=timing(rows, changes),
                admission_distinct=dict(initial_prompt=1, first_receipt=1, second_prompt=4,
                                        second_minus_first_thought=1))


def timing(rows, changes):
    """Post hoc check of the published 119 review annotation. Never used in compose."""
    tr, = [r for r in rows if r["arm"] == "native_cdea" and r["round"] == 1
           and r["case"].split("/")[1] == "admission"]
    requests = [x["step"] for x in changes if (x["case"], x["repeat"]) == (tr["case"], tr["round"])]
    steps = tr["steps"]
    assertion, correction = steps[6:8]
    term = assertion["action_input"]["name"]
    require(assertion["action_input"]["resource_type"] == "service" and
            f"{term} pod is running and ready" in assertion["raw_model_output"].lower(), "claim")
    tables = [x for x in steps[:6] if x["action_name"] == "GetResources"
              and x["action_input"]["resource_type"] == "pods"]
    refs = [x["step_id"] for x in tables]
    require(refs == [1, 4] and all(term not in x["observation"] and
            visible(assertion["prompt"], NS(**x)) for x in tables), "claim sources")
    require(requests == [3] and MARKER not in assertion["prompt"] and
            MARKER not in correction["prompt"], "delivery timing")
    require(re.search(r"^Endpoints:[ \t]*$", assertion["observation"], re.M)
            and assertion["observation"] in correction["prompt"]
            and f"no {term} pod" in correction["raw_model_output"].lower()
            and correction["action_input"]["resource_type"] == "deployments"
            and re.search(r"^" + re.escape(term) + r"\s+0/1\s+0\s+0\s+", correction["observation"], re.M),
            "correction")
    return dict(coverage=requests, visible_pod_lists=refs, unsupported_running_ready=7,
                lead=4, coverage_at_claim=False, empty_endpoints=7, corrected=8, zero_ready=8)


def projected(v, rendered, builders, registry, counts):
    """Replace archived advice with current v3 in both copies. Fixed actions, no new reads."""
    ac = NS(ledger=u.audit.PlacementLedger("boutique"), records=[], registry=registry)
    ac.ledger.gap_history = prev.OnlineGapHistory()
    state = NS(history=[], active_symptom_id=None, current_step=0,
               question=v["question"], max_steps=v["max_steps"])
    prior, changes = [], []
    for i, s in enumerate(v["steps"]):
        label, original = rendered[i]
        base = builders[int(label.startswith("reference"))].build(state)
        require(original.startswith(base), "projection boundary")
        notice = u.audit.advance(ac, state.history, address=True)
        packet = ac.records[-1]["packet"] if i else None
        require(notice == render(packet), "projection packet")
        prompt = protocol.add_reminder(base + notice, True)
        extra = diff(prompt, packet, prior, counts)
        if target(packet):
            changes.append(dict(step=i+1, refs=packet["refs"], added_chars=extra,
                                archived_render=label, action=s["action_name"],
                                resource=(s["action_input"] or {}).get("resource_type")))
        item = NS(**s, prompt=prompt)
        state.history.append(item)
        state.current_step += 1
        if item.action_type == "tool":
            prev.observe(ac, item)
            prior.append(event(item, ac.ledger.entries[-1]["status"]))
        if s["action_name"] == "SelectSymptom" and not s["error"]:
            state.active_symptom_id = s["action_input"]["symptom_id"]
    return changes


def historical(folder):
    prev.restore_helpers(folder)
    u.restore(folder, include=lambda p: p.name in {"trace.json", "model.jsonl", "result.json",
                                                   "summary.json", "advice.json", "routing.json"})
    with (u.STUDY/"exposure_inventory.csv").open(encoding="utf8") as f:
        allowed = {r["id"] for r in csv.DictReader(f) if r["system"] == "boutique" and r["role"] == "development"}
    with u.patch.object(u.cloudops, "KubernetesTools"):
        registry = u.cloudops.build_tool_registry(u.cloudops.create_k8s_tools(str(u.AGENT), system="boutique"))
    builders, counts, cases, records = u.context(), Counter(), set(), []
    for p in sorted(folder.rglob("trace.json")):
        v = u.read(p)
        seq = v.get("steps") or []
        if not seq:
            continue
        counts["nonempty"] += 1
        key = sha256(p.read_bytes()).hexdigest()[:9]
        journal = u.logs(p.with_name("model.jsonl"))
        links = u.align(seq, journal)
        if not links or not all(journal[j]["model"] == "qwen3.8-flash" for j in links):
            counts["not_all_aligned_qwen"] += 1
            continue
        if "boutique_scheduling_lab" in str(p) or not (p.with_name("result.json").exists()
                                                       or (p.parent.parent/"summary.json").exists()):
            counts["lab_or_unresolved"] += 1
            continue
        cid = u.case(p)
        try:
            rendered = list(u.reconstruct(p, v, builders))
        except IndexError as exc:
            require(any(f.name == "quota_note" for f in extract_tb(exc.__traceback__)), "unexpected IndexError")
            counts["invalid_archived_route"] += 1
            continue
        if not all(rendered):
            counts["partial_prompt"] += 1
            continue
        require(v["system_name"] == "boutique" and sha256(cid.encode()).hexdigest()[:20] in allowed, "scope")
        visits = projected(v, rendered, builders, registry, counts)
        # Check protection after a recorded controller detail, independent of the algorithm.
        for s in seq:
            if re.search(r"^Controlled By:\s+DaemonSet/", s["observation"] or "", re.M):
                counts["daemonset_details"] += 1
                require(not any(e["step"] > s["step_id"] for e in visits), "later coverage on DaemonSet")
        cases.add(cid)
        counts["traces"] += 1
        if visits:
            records.append(dict(trace=key, case=cid, visits=visits))
    counts.update(cases=len(cases), reached_cases=len({x["case"] for x in records}), reached_traces=len(records))
    # Post hoc annotation only. A changed earlier input is not a delivered note at claim time.
    for row in records:
        if row["trace"] in u.CLAIMS:
            n, _ = u.CLAIMS[row["trace"]]
            changed = [e["step"] for e in row["visits"] if e["added_chars"]]
            row.update(claim=n, lead=n-min(changed) if changed else None, at_claim=n in changed)
    require({r["trace"] for r in records if "claim" in r} == set(u.CLAIMS), "missing annotated trace")
    counts["annotated_before"] = sum(r.get("lead", 0) > 0 for r in records)
    counts["annotated_same_request"] = sum(r.get("at_claim", False) for r in records)
    require(counts["changed"] == counts["coverage"] == 29 and counts["requests"] == 1233, "projection set")
    return dict(counts=counts, coverage=records)


def controls(rows):
    """Freeze a genuine 119 packet; perturb only visible evidence or binding, never the action policy."""
    packet = next(x["packet"] for t in rows for x in t.get("advice", []) if target(x["packet"]))
    ns = packet["check"]["arguments"]["namespace"]
    args = dict(resource_type="pods", namespace=ns)
    table = "NAME READY STATUS RESTARTS AGE\nsample-a 1/1 Running 0 10s"
    checks = {}

    def trial(label, expected=False, *, data=table, parameters=None, alert=EMPTY, status="observed",
              error=None, thought="Thought: inspect\n", alter=lambda p: p, allow=True):
        first = NS(step_id=1, action_type="tool", action_name="GetResources",
                   action_input=parameters or args, observation=data, status=status, error=error)
        second = NS(step_id=2, action_type="tool", action_name="GetAlerts", action_input={},
                    observation=alert, status="observed", error=None)
        history = [first, second]
        p = "## Previous Steps"
        for x in history:
            p += (f"\n\nStep {x.step_id}\n{thought}Action: {x.action_name}\n"
                  f"Action Input: {x.action_input}\nObservation: {x.observation}")
        p = alter(p + "\n\n## Current Case\nQuestion: test" + render(packet) + END)
        actual = compose(p, packet if allow else None, history)
        require((p != actual) == expected, label)
        checks[label] = "added" if expected else "silent"

    trial("healthy_visible_row", True)
    trial("no_thought_line", True, thought="")
    trial("name_change", True, data=table.replace("sample-a", "renamed"))
    trial("running_not_ready", data=table.replace("1/1", "0/1"))
    trial("restart", data=table.replace("0 10s", "1 10s"))
    trial("pending", data=table.replace("Running", "Pending"))
    trial("empty", data="No resources found in namespace.", status="unknown")
    trial("unverified", status="unknown")
    trial("failed", error="timeout")
    trial("partial_parse", data=table + "\nmalformed")
    trial("repeated_row", data=table + "\n" + table.splitlines()[-1])
    trial("active_alert", alert="Metric anomaly")
    trial("label_filter", parameters=dict(args, label_selector="role=api"))
    trial("field_filter", parameters=dict(args, field_selector="status.phase=Running"))
    trial("limited", parameters=dict(args, limit=1))
    trial("wrong_scope", parameters=dict(args, namespace="other"))
    trial("wrong_resource", parameters=dict(args, resource_type="services"))
    trial("named", parameters=dict(args, name="sample-a"))
    trial("missing_observation", alter=lambda p: p.replace(table, ""))
    trial("moved_source", alter=lambda p: p.replace("Step 1\n", "Step 3\n"))
    trial("duplicate_step", alter=lambda p: "\nStep 1\n" + p)
    trial("copied_marker", alter=lambda p: render(packet) + p)
    trial("no_planner_packet", allow=False)
    trial("missing_protocol", alter=lambda p: p.removesuffix(END))
    trial("automatic_tail", alter=lambda p: p + "\n\n## CDEA supplemental tool receipts\n[]")
    return checks

if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        rows = u.audit.records()
        result = dict(note=NOTE, controls=controls(rows), recorded=recorded(rows), projected=historical(Path(tmp)))
        print(json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False))
