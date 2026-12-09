"""Run the three frozen v2.2 pilot probes with the local snapshot interface."""

import argparse
import ast
import copy
import hashlib
import json
import platform
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import pydantic
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "cloudopsbench_path_audit"))
from audit_attribution import CPU_QUOTA, MISSING_ACCOUNT, cpu
from audit_cold_start import field, label_map, mysql_declared_target, rows
from evidence_semantics import record_decision, response_status


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Snapshot:
    def __init__(self, source, case):
        from runtime.core import ToolExecutor
        from tools.cloudops import create_k8s_tools

        self.case = case
        self.path = source / "benchmark" / case
        metadata = json.loads((self.path / "metadata.json").read_text(encoding="utf-8"))
        self.public = {key: metadata[key] for key in ("query", "namespace")}
        self.namespace = self.public["namespace"]
        system = {"boutique": "boutique", "trainticket": "train-ticket"}[case.split("/")[0]]
        self.registry = {tool.name: tool for tool in create_k8s_tools(str(self.path), system=system)}
        self.executor = ToolExecutor(self.registry)
        self.calls = []

    def call(self, tool, **params):
        schema = self.registry[tool].args_schema
        require(set(params) <= set(schema.model_fields), f"Unknown parameter for {tool}")
        schema.model_validate(params, strict=True)
        result = self.executor.execute(tool, params)
        raw = result["observation"] or ""
        self.calls.append({
            "ref": len(self.calls) + 1, "tool": tool, "args": params,
            "executor_success": result["success"], "executor_error": result["error"],
            "response_status": response_status(raw), "sha256": sha(raw.encode()),
        })
        # Store only the attributes used by these probes. YAML can contain secrets.
        if tool == "DescribeResource":
            keys = ("Name:", "Namespace:", "Selector:", "Endpoints:", "Controlled By:",
                    "Replicas:", "Status:", "Labels:", "NewReplicaSet:", "OldReplicaSets:")
            self.calls[-1]["excerpt"] = [
                line for line in raw.splitlines()
                if line.startswith(keys) or re.search(
                    r"Failed(Create|Scheduling)|SuccessfulCreate|requests\.cpu|Port:|\bcpu:", line
                )
            ]
        return raw

    def describe(self, kind, name):
        return self.call("DescribeResource", resource_type=kind, name=name, namespace=self.namespace)

    def listing(self, kind, **params):
        return self.call("GetResources", resource_type=kind, namespace=self.namespace, **params)

    def record(self):
        return {"case": self.case, "public": self.public, "tool_count": len(self.registry),
                "calls": self.calls}


def named(raw, namespace, name):
    return field(raw, "Name") == name and field(raw, "Namespace") == namespace


def workload_prefix(snapshot, app, deployment=None):
    if deployment is None:
        deployment = snapshot.describe("deployment", app)
    require(named(deployment, snapshot.namespace, app), "Unbound Deployment")
    replica = field(deployment, "NewReplicaSet").split()[0]
    detail = snapshot.describe("replicaset", replica)
    require(named(detail, snapshot.namespace, replica)
            and field(detail, "Controlled By") == "Deployment/" + app, "Unbound ReplicaSet")
    return deployment, replica, detail


@dataclass(frozen=True)
class Action:
    signature: str
    outputs: frozenset
    prerequisites: frozenset = frozenset()


def choose(slots, branches, actions, attempted, remaining, policy):
    """Single-question selection. Branches retain their support/refute direction."""
    pending = [a for a in sorted(actions, key=lambda a: a.signature) if a.signature not in attempted]
    ready = [a for a in pending if a.prerequisites <= slots and a.outputs - slots]
    if not ready or remaining < 1:
        return None
    needed = set.union(*(set(b) for _, b in branches)) - slots
    if policy == "direct_fill":
        return max(ready, key=lambda a: len(a.outputs & needed)).signature
    reached = set(slots)
    while True:
        expanded = reached.union(*(a.outputs for a in pending if a.prerequisites <= reached))
        if expanded == reached:
            break
        reached = expanded
    reachable = [(d, b) for d, b in branches if b <= reached]
    direct = lambda a: len({d for d, b in reachable if b <= slots | a.outputs})
    first = max(ready, key=direct)
    if direct(first):
        return first.signature
    if remaining == 1 or not reachable:
        return None
    _, branch = min(reachable, key=lambda db: (len(db[1] - slots), db[0], sorted(db[1])))
    closure = branch - slots
    while True:
        expanded = closure.union(*(a.prerequisites - slots for a in pending if a.outputs & closure))
        if expanded == closure:
            break
        closure = expanded
    relevant = [a for a in ready if a.outputs & closure]
    if not relevant:
        return None
    return max(relevant, key=lambda a: (len(a.outputs & (branch - slots)),
                                        len(a.outputs & closure))).signature


def selector_verdict(selector, bound_labels, complete):
    if not selector or not bound_labels:
        return "unknown"
    if any(all(labels.get(k) == v for k, v in selector.items()) for labels in bound_labels):
        return "refutes"
    return "supports" if complete else "unknown"


def described_pod(raw, ns, pod, replica):
    values = []
    lines = iter(raw.splitlines())
    for line in lines:
        if line.startswith("Labels:"):
            values.append(line.split(":", 1)[1].strip())
            for other in lines:
                if not other.startswith(" "):
                    break
                values.append(other.strip())
            break
    labels = label_map(",".join(values))
    owner = named(raw, ns, pod) and field(raw, "Controlled By") == "ReplicaSet/" + replica
    return owner, labels


def p1_run(source, case, policy, mutation=None):
    s = Snapshot(source, case)
    app = "currencyservice"  # Declared intended Service/workload pair in the fixed question.
    service = s.describe("service", app)
    selector = label_map(field(service, "Selector"))
    require(selector and named(service, s.namespace, app), "Missing scoped selector")
    deployment, replica, detail = workload_prefix(s, app)
    endpoints = s.listing("endpoints")
    endpoint_row = rows(endpoints, ["NAME", "ENDPOINTS", "AGE"]).get(app)
    s.calls[-1]["excerpt"] = endpoint_row
    require(endpoint_row and endpoint_row[1] == "<none>", "Missing explicit empty Endpoints row")
    prefix_calls = len(s.calls)
    pod_list = s.listing("pods")
    candidates = [name for name in rows(pod_list, ["NAME", "READY", "STATUS"])
                  if name.startswith(replica + "-")]
    s.calls[-1]["excerpt"] = candidates
    require(len(candidates) == 1, "The pilot expects one candidate; a name alone is not binding")
    pod = candidates[0]
    # Operational proxy limited to the active workload in these fixed cases.
    complete = (field(deployment, "OldReplicaSets") == "<none>"
                and re.search(r"1 desired .*?\| 1 total", field(deployment, "Replicas")) is not None
                and field(detail, "Replicas") == "1 current / 1 desired")
    slots = {"complete"} if complete else set()
    actions = [
        Action("DescribeResource", frozenset({"owner", "labels"})),
        Action("GetResources", frozenset({"labels"})),
    ]
    branches = [("supports", {"complete", "owner", "labels"}), ("refutes", {"owner", "labels"})]
    attempted = set()
    trajectory = [{"action": "GetResources/pods", "effect": "candidate_discovered", "ref": len(s.calls)}]
    owner = False
    labels = None
    verdict = "unknown"
    while verdict == "unknown":
        next_action = choose(slots, branches, actions, attempted, 3 - len(trajectory), policy)
        if next_action is None:
            break
        attempted.add(next_action)
        if next_action == "DescribeResource":
            raw = s.describe("pod", pod)
            if mutation == "wrong_namespace":
                raw, replacements = re.subn(r"(?m)^Namespace:\s+\S+", "Namespace: other", raw)
                require(replacements == 1, "Mutation did not modify precisely one namespace field")
            owner, actual_labels = described_pod(raw, s.namespace, pod, replica)
            if owner and actual_labels is not None:
                labels = actual_labels
        else:
            raw = s.listing("pods", name=pod, show_labels=True)
            records = rows(raw, ["NAME", "READY", "STATUS"])
            row = records.get(pod)
            scoped_labels = label_map(row[-1]) if row and "LABELS" in raw.splitlines()[0] else None
            if owner and scoped_labels is not None:
                labels = scoped_labels
            s.calls[-1]["excerpt"] = {"row_exists": bool(row), "labels": scoped_labels}
        if owner:
            slots.add("owner")
        if labels is not None:
            slots.add("labels")
        verdict = selector_verdict(selector, [labels] if labels is not None and owner else [], complete)
        trajectory.append({"action": next_action, "facts": sorted(slots), "ref": len(s.calls),
                           "effective_response": response_status(raw), "verdict": verdict})
    return {**s.record(), "policy": policy, "mutation": mutation, "prefix_calls": prefix_calls,
            "trajectory": trajectory, "selector": selector, "pod_labels": labels,
            "completeness_proxy": complete, "verdict": verdict,
            "post_prefix_calls": len(trajectory),
            "calls_to_first_valid_verdict": len(trajectory) if verdict != "unknown" else None}


def measured(name, observed, expected):
    return {"test": name, "observed": observed, "expected": expected, "match": observed == expected}


def p1(source):
    runs, tests = [], []
    for case, expected in [("boutique/service/50", "supports"), ("boutique/scheduling/90", "refutes")]:
        for policy in ("cdea", "direct_fill"):
            run = p1_run(source, case, policy)
            runs.append(run)
            tests.append(measured(f"{case}/{policy}", run["verdict"], expected))
    bad = p1_run(source, "boutique/service/50", "cdea", mutation="wrong_namespace")
    runs.append(bad)
    tests += [
        measured("wrong_namespace_verdict", bad["verdict"], "unknown"),
        measured("failed_signature_not_retried",
                 sum(step["action"] == "DescribeResource" for step in bad["trajectory"]), 1),
        measured("empty_or_not_found_unknown",
                 [response_status(x) for x in ("", "Error from server (NotFound): pod absent")],
                 ["unknown", "unknown"]),
        measured("missing_labels", described_pod("Name: x\nNamespace: n\nControlled By: ReplicaSet/r",
                                                 "n", "x", "r"), (True, None)),
        measured("partial_mismatch", selector_verdict({"env": "prod"}, [{"app": "x"}], False), "unknown"),
        measured("partial_match", selector_verdict({"env": "prod"}, [{"env": "prod"}], False), "refutes"),
    ]
    actions = [Action("discover", frozenset({"identity"})),
               Action("read", frozenset({"evidence"}), frozenset({"identity"})),
               Action("irrelevant", frozenset({"background"}))]
    branches = [("supports", {"evidence"})]
    tests.extend([
        measured("dependency_first", choose(set(), branches, actions, set(), 2, "cdea"), "discover"),
        measured("cannot_finish_dependency_with_one", choose(set(), branches, actions, set(), 1, "cdea"), None),
        measured("known_identity_one_call", choose({"identity"}, branches, actions, set(), 1, "cdea"), "read"),
        measured("failed_discovery_removed_from_closure",
                 choose(set(), branches, actions, {"discover"}, 2, "cdea"), None),
    ])
    return {"runs": runs, "checks": tests}


def age(token):
    value, unit = re.fullmatch(r"(\d+)([smh])", token).groups()
    u = {"s": 1, "m": 60, "h": 3600}[unit]
    return [max(0, int(value) * u - u), int(value) * u + u]


def age_order(quota, account_events, account_presence):
    return (quota[1] < min(event[0] for event in account_events)
            and quota[1] < account_presence[0])


def quota_amount(quantity_scope, expected_scope, used, request, hard):
    return used + request > hard if quantity_scope == expected_scope else None


def competition_gate(*, common_clock, later, target, local, clear_events, link):
    cleared = common_clock and later and target == "current_blocker" and local and clear_events
    return {"cleared": bool(cleared), "eligible": bool(cleared and link)}


def log_lines(value):
    if isinstance(value, str):
        yield from value.splitlines()
    elif isinstance(value, list):
        for item in value:
            yield from log_lines(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from log_lines(item)


def decode_log(raw):
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        try:
            return ast.literal_eval(raw)
        except (ValueError, SyntaxError):
            return raw


def p2(source):
    s = Snapshot(source, "boutique/admission/13")
    deployment_list = s.listing("deployments")
    nonready = [name for name, row in rows(deployment_list, ["NAME", "READY"]).items()
                if re.fullmatch(r"0/[1-9]\d*", row[1])]
    s.calls[-1]["excerpt"] = nonready
    require(len(nonready) == 1, "Expected a single visibly unavailable deployment")
    app = nonready[0]
    deployment, replica, detail = workload_prefix(s, app)
    account = field(deployment, "Service Account")
    rejected = [line.strip() for line in detail.splitlines() if re.match(r"\s*Warning\s+FailedCreate", line)]
    account_events = [line for line in rejected if MISSING_ACCOUNT.search(line)
                      and f"{s.namespace}/{account}:" in line]
    quota_events = [(line, CPU_QUOTA.search(line)) for line in rejected if CPU_QUOTA.search(line)]
    require(account_events and quota_events, "Need both scoped rejection mechanisms")
    quota_event, quota_match = min(quota_events, key=lambda x: age(x[0].split()[2])[1])
    quota_name, requested, historical_used, historical_hard = quota_match.groups()
    quota = s.describe("resourcequota", quota_name)
    require(named(quota, s.namespace, quota_name), "Unbound quota")
    quota_row = re.search(r"(?m)^requests\.cpu\s+(\S+)\s+(\S+)", quota)
    template_request = re.search(r"(?m)^    Requests:\r?\n\s+cpu:\s*(\S+)", detail)
    require(quota_row and template_request and len(re.findall(r"(?m)^    Requests:", detail)) == 1,
            "Need the single observed template CPU request and quota row")
    used, hard = map(cpu, quota_row.groups())
    request = cpu(template_request[1])
    namespace_events = s.listing("events")
    pod_token = re.search(r'pods "([^"]+)"', quota_event)[1]
    related = [line for line in namespace_events.splitlines() if replica in line]
    same_message = [line for line in related if f'pods "{pod_token}"' in line]
    s.calls[-1]["excerpt"] = same_message
    account_list = s.listing("serviceaccounts", name=account)
    account_row = rows(account_list, ["NAME", "SECRETS", "AGE"])[account]
    s.calls[-1]["excerpt"] = account_row
    account_ages = [line.split()[2] for line in account_events]
    q_age = quota_event.split()[2]
    presence_age = account_row[2]
    legacy_later = age_order(age(q_age), [age(a) for a in account_ages], age(presence_age))
    local = (quota_amount(field(quota, "Namespace"), s.namespace, used, request, hard)
             and request == cpu(requested) and cpu(historical_used) + cpu(requested) > cpu(historical_hard)
             and bool(re.search(r"ReplicaFailure\s+True\s+FailedCreate", deployment))
             and field(detail, "Replicas") == "0 current / 1 desired"
             and field(deployment, "OldReplicaSets") == "<none>"
             and f'pods "{replica}-' in quota_event)
    clear = (not re.search(r"(?m)^\s*Normal\s+SuccessfulCreate", detail)
             and len(account_events) + len(quota_events) == len(rejected))
    # The two text views expose relative ages only, with no attested shared clock.
    # Link=True below is a fixed test input shared by both competition gates.
    observed = dict(common_clock=False, later=legacy_later, target="current_blocker",
                    local=local, clear_events=clear, link=True)
    legacy = competition_gate(**(observed | {"common_clock": True}))
    actual = competition_gate(**observed)
    control = observed | {"common_clock": True}
    tests = [
        measured("relative_age_would_clear", legacy["cleared"], True),
        measured("unattested_clock_keeps_competition", actual["cleared"], False),
        measured("aligned_current_control", competition_gate(**control)["eligible"], True),
        measured("aligned_inception_still_blocked",
                 competition_gate(**(control | {"target": "inception"}))["cleared"], False),
        measured("aligned_but_missing_link",
                 competition_gate(**(control | {"link": False}))["eligible"], False),
        measured("overlapping_time",
                 competition_gate(**(control | {"later": age_order(age("21s"), [age("22s")],
                                                                  age("50s"))}))["cleared"], False),
        measured("later_or_overlapping_success",
                 competition_gate(**(control | {"clear_events": False}))["cleared"], False),
        measured("wrong_namespace_quota_value",
                 quota_amount("other", s.namespace, used, request, hard), None),
        measured("wrong_namespace_keeps_competition",
                 competition_gate(**(control | {"local": False}))["cleared"], False),
    ]
    admission = {**s.record(), "app": app, "replicaset": replica, "quota": quota_name,
                 "used_request_hard": list(map(str, (used, request, hard))),
                 "rs_quota_age": q_age, "rs_account_ages": account_ages, "account_list_age": presence_age,
                 "namespace_event_same_message_ages": [line.split()[0] for line in same_message],
                 "rs_quota_age_envelope": age(q_age), "namespace_event_age_envelopes":
                     [age(line.split()[0]) for line in same_message],
                 "scope_gate_input": observed, "relative_age_only_gate": legacy, "scope_gate": actual,
                 "link_is_controlled_input": True}

    t = Snapshot(source, "trainticket/runtime/58")
    pods = t.listing("pods")
    crash = [name for name, row in rows(pods, ["NAME", "READY", "STATUS"]).items()
             if row[2] == "CrashLoopBackOff"]
    t.calls[-1]["excerpt"] = crash
    require(len(crash) == 1, "Expected one visibly crash-looping Pod")
    instance = t.describe("pod", crash[0])
    require(named(instance, t.namespace, crash[0]), "Unbound client Pod")
    owner_kind, rs = field(instance, "Controlled By").split("/", 1)
    require(owner_kind == "ReplicaSet", "Expected ReplicaSet")
    owner = t.describe("replicaset", rs)
    require(named(owner, t.namespace, rs), "Unbound client ReplicaSet")
    deployment_kind, client = field(owner, "Controlled By").split("/", 1)
    require(deployment_kind == "Deployment", "Expected Deployment owner")
    raw = t.call("GetAppYAML", app_name=client)
    host, declared = mysql_declared_target(raw, t.namespace, client)
    t.calls[-1]["excerpt"] = {"declared_host": host, "declared_port": declared}
    service = t.describe("service", host)
    require(named(service, t.namespace, host), "Unbound target Service")
    ports = {int(n) for n in re.findall(r"(?m)^Port:\s+(?:\S+\s+)?(\d+)/TCP\b", service)}
    require(ports, "Expected TCP ports")
    refusal_counts = {}
    paired = False
    target = re.compile(rf"(?<![\w.-]){re.escape(host)}(?:\.{re.escape(t.namespace)})?:{declared}\b", re.I)
    for tool in ("GetErrorLogs", "GetRecentLogs"):
        raw = t.call(tool, namespace=t.namespace, service_name=client)
        found = [line for line in log_lines(decode_log(raw)) if re.search(r"connection refused", line, re.I)]
        paired |= any(target.search(line) for line in found)
        refusal_counts[tool] = len(found)
        evidence = re.search(r"[^\n]{0,60}connection refused[^\n]{0,45}", found[0], re.I) if found else None
        t.calls[-1]["excerpt"] = evidence[0] if evidence else None
    mismatch = declared not in ports
    tests.extend([measured("declared_mismatch", mismatch, True),
                  measured("linked_failure_in_log_views", paired, False)])
    mysql = {**t.record(), "client": client, "host": host, "declared_port": declared,
             "tcp_ports": sorted(ports), "refusal_lines_by_view": refusal_counts,
             "explicit_declared_endpoint_in_refusal_line": paired, "runtime_adoption": "unknown",
             "local_gate": "eligible" if mismatch else "withheld",
             "attribution_gate": "withheld",
             "attribution_gaps": ["runtime_adoption", "failed_connection_target_link"]}

    def review(available, independent_value):
        gaps = {"runtime_adoption", "failed_connection_target_link"}
        return "continue" if gaps <= available or independent_value else "abstain"

    # Hypothetical capabilities, not a statement about all TrainTicket tools.
    only_one = {"failed_connection_target_link"}
    tests.extend([
        measured("incomplete_joint_path_no_independent_value", review(only_one, False), "abstain"),
        measured("incomplete_joint_path_independent_refutation", review(only_one, True), "continue"),
        measured("joint_path_whole_available", review({"runtime_adoption"} | only_one, False), "continue"),
    ])
    return {"admission": admission, "mysql": mysql, "checks": tests}


def p3():
    from evaluation import extract_final_answer_payload
    from harness.harness import CloudOpsHarness
    from runtime.core import CaseState, OutputParser

    top = ("scope-a/workload-a", "quota blocker")
    admitted = {top, ("scope-a/workload-a", "historical account"), ("scope-a/service-b", "routing")}
    predictions = [top, ("scope-a/workload-a", "historical account"), ("scope-a/service-b", "routing")]
    payload = {"key_evidence_summary": "Synthetic interface fixture.",
               "top_3_predictions": [dict(rank=i, fault_object=obj, root_cause=cause)
                                     for i, (obj, cause) in enumerate(predictions, 1)]}
    validate = OutputParser.validate_submit_payload

    def guard(candidate):
        if error := validate(candidate):
            return error
        claims = [(item["fault_object"], item["root_cause"]) for item in candidate["top_3_predictions"]]
        if claims[0] != top:
            return "verified_top1_mismatch"
        if len(set(claims)) != len(claims) or not set(claims) <= admitted:
            return "unadmitted_or_duplicate_prediction"
        return None

    variants = {"compliant": payload}
    for name, key, value, index in [
        ("wrong_object", "fault_object", "scope-b/workload-a", 0),
        ("wrong_mechanism", "root_cause", "account missing", 0),
        ("invented_rank3", "root_cause", "unsupported filler", 2),
        ("wrong_rank", "rank", 8, 1),
    ]:
        changed = copy.deepcopy(payload)
        changed["top_3_predictions"][index][key] = value
        variants[name] = changed
    variants["one_candidate"] = payload | {"top_3_predictions": payload["top_3_predictions"][:1]}

    class Scripted:
        def __init__(self, candidate):
            self.text = "Action: Submit\nAction Input: " + json.dumps(candidate)
            self.calls = 0

        def generate(self, _prompt):
            self.calls += 1
            return {"text": self.text}

    class Tools:
        calls = 0

        def execute(self, *_args):
            self.calls += 1
            raise AssertionError("No actual tool is involved in the submit fixture")

    class Prompt:
        def build(self, _state):
            return "Synthetic interface fixture."

    class Trace:
        def __init__(self):
            self.history = []

        def save_case_state(self, state):
            self.history.append(state.to_dict())

    harness_runs = {}
    checks = []
    for name, candidate in variants.items():
        model, tools, trace = Scripted(candidate), Tools(), Trace()
        state = CaseState("synthetic", "boutique", "Synthetic interface fixture.", max_steps=2)
        CloudOpsHarness(Prompt(), model, OutputParser(), tools, trace, None).run_case(state)
        parsed, answer_source = extract_final_answer_payload(trace.history[-1])
        harness_runs[name] = {
            "native_error": validate(candidate), "extra_guard_error": guard(candidate),
            "model_calls": model.calls, "tool_calls": tools.calls, "stop_reason": state.stop_reason,
            "official_extracted": bool(parsed), "extraction_source": answer_source,
            "traces": trace.history,
        }
        expected_native = name not in {"one_candidate", "wrong_rank"}
        checks.extend([
            measured(f"{name}/native_extracted", bool(parsed), expected_native),
            measured(f"{name}/extra_guard", guard(candidate) is None, name == "compliant"),
            measured(f"{name}/model_call_count", model.calls, 1 if expected_native else 2),
        ])

    drafts = {"steps": [{"step_id": 1, "final_answer": payload}]}
    draft_source = extract_final_answer_payload(drafts)[1]
    checks.append(measured("step_level_draft_visible_to_official_reader", draft_source, "step_1_final_answer"))
    safe = {}
    for decision in ("accept", "continue", "abstain", "format_incomplete", "max_steps"):
        kwargs = {"accepted_payload": payload, "validate_submit": guard} if decision == "accept" else {}
        safe[decision] = record_decision(drafts, decision, **kwargs)
        checks.append(measured(f"sanitized/{decision}/official_extraction",
                               bool(extract_final_answer_payload(safe[decision])[0]), decision == "accept"))
    return {"harness": harness_runs, "sanitized_traces": safe, "checks": checks}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    official = source / "agents" / "cloudops_skill_agent"
    sys.path.insert(0, str(official))
    require(args.out.resolve().is_relative_to(HERE), "Output must stay in pilot folder")
    pinned_sources = [official / name for name in
                      ("tools/cloudops.py", "tools/snapshot.py", "runtime/core.py",
                       "harness/harness.py", "evaluation.py")]
    pinned_sources += [HERE / name for name in ("run_pilot.py", "预实验协议.md", "研究方案v2.2.md")]
    pinned_sources += [HERE.parent / "cloudopsbench_path_audit" / name for name in
                       ("audit_cold_start.py", "audit_attribution.py", "evidence_semantics.py")]
    report = {"source": str(source), "python": platform.python_version(), "pydantic": pydantic.__version__,
              "pyyaml": yaml.__version__, "sha256": {str(p): sha(p.read_bytes()) for p in pinned_sources},
              "P1": p1(source), "P2": p2(source), "P3": p3()}
    report["summary"] = {name: {"matches": sum(check["match"] for check in result["checks"]),
                                "checks": len(result["checks"])}
                         for name, result in report.items() if name in {"P1", "P2", "P3"}}
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0 if all(r["matches"] == r["checks"] for r in report["summary"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
