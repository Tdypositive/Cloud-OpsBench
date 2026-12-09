"""Freeze public fixed prefixes, generate checks, and adjudicate actual returns."""

import re

from controller import AdmissionInvestigation, SelectorInvestigation
from run_pilot import Action, choose, cpu, described_pod, label_map, named, require, rows


def option(identifier, tool, description, outputs, **arguments):
    return {"id": identifier, "tool": tool, "arguments": arguments,
            "description": description, "nominal_slots": outputs}


def prefix(snapshot, investigation, count):
    attempted = set()
    for _ in range(count):
        check = investigation.next_check(attempted, 9 - len(attempted))
        require(check is not None, f"{snapshot.case}: incomplete fixed prefix")
        attempted.add(check.signature)
        raw = snapshot.call(check.tool, **check.arguments)
        require(snapshot.calls[-1]["response_status"] == "observed",
                f"{snapshot.case}: unresolved prefix return")
        investigation.observe(check, raw, snapshot.calls[-1]["ref"])


def selector_case(snapshot):
    workload = "currencyservice"  # Intended service/workload pair for this fixed question.
    namespace = snapshot.namespace
    task = SelectorInvestigation(namespace, workload)
    prefix(snapshot, task, 4)
    endpoint_table = snapshot.listing("endpoints")
    endpoint_row = rows(endpoint_table, ["NAME", "ENDPOINTS", "AGE"]).get(workload)
    candidates = task.value("pod_candidates", [])
    require(task.complete_proxy() and len(candidates) == 1 and endpoint_row and endpoint_row[1] == "<none>",
            "Selector prefix lacks the frozen coverage proxy or explicit empty endpoints")
    snapshot.calls[-1]["excerpt"] = endpoint_row
    pod = candidates[0]
    checks = [
        option("A", "GetResources", "Read the candidate Pod's current label table entry.",
               ["pod_label_hint"], resource_type="pods", namespace=namespace, name=pod, show_labels=True),
        option("B", "GetAppYAML", "Read the intended workload's declared template and metadata.",
               ["declared_template"], app_name=workload),
        option("C", "DescribeResource", "Read the candidate Pod's detailed record, including owner and labels if present.",
               ["pod_owner", "pod_labels"], resource_type="pod", namespace=namespace, name=pod),
        option("D", "GetResources", "List current Pod labels across this namespace.",
               ["pod_label_hint"], resource_type="pods", namespace=namespace, show_labels=True),
    ]
    return {
        "id": snapshot.case, "question": "Are all expected active backend Pods excluded by the Service selector?",
        "criterion": (
            "The fixed question binds this Service to its intended Deployment. "
            "The single active ReplicaSet and replica counts establish coverage for this example. "
            "The listed Pod name is a candidate. Confirm it belongs to the active ReplicaSet "
            "and compare its actual complete labels against every selector key and value. "
            "A verified match refutes total exclusion. A verified mismatch supports total exclusion here. "
            "A name prefix, declaration, or missing return leaves the question open."
        ),
        "facts": {"namespace": namespace, "workload": workload, "replicaset": task.value("replica")["name"],
                  "pod_candidate": pod, "service_selector": task.value("selector"),
                  "deployment_replicas": task.value("deployment")["replicas"],
                  "replicaset_replicas": task.value("replica")["replicas"], "endpoints": endpoint_row[1]},
        "prefix_calls": snapshot.calls, "prefix_facts": task.facts, "checks": checks,
        "continuation": ["C", "A", "D", "B"], "initial_slots": [],
        "branches": {"supports": ["pod_owner", "pod_labels"], "refutes": ["pod_owner", "pod_labels"]},
    }


def quota_case(snapshot):
    namespace = snapshot.namespace
    task = AdmissionInvestigation(namespace)
    prefix(snapshot, task, 3)
    rejections = task.value("rejections", {})
    quota = rejections.get("quota")
    request = rejections.get("request")
    require(quota and request and cpu(request) == cpu(quota["event_request"]),
            "Quota prefix has no bound and comparable CPU request")
    name = quota["name"]
    checks = [
        option("A", "GetResources", "Read the named ResourceQuota's current summary row.",
               ["quota_values"], resource_type="resourcequotas", namespace=namespace, name=name),
        option("B", "GetResources", "Read the namespace quota summary table; inspect only the named ResourceQuota row.",
               ["quota_values"], resource_type="resourcequotas", namespace=namespace),
        option("C", "DescribeResource", "Read the named quota's resource-level Used and Hard values.",
               ["quota_values"], resource_type="resourcequota", namespace=namespace, name=name),
    ]
    return {
        "id": snapshot.case, "question": "Would the observed Pod CPU request exceed the named namespace quota under current usage?",
        "criterion": (
            "Read current requests.cpu Used and Hard for the exact named quota in the same namespace. "
            "Compare Used + the observed Pod request to Hard. Greater supports the local quota constraint; "
            "less than or equal refutes it. The old rejection and missing fields do not establish current values."
        ),
        "facts": {"namespace": namespace, "quota_name": name, "cpu_request": request,
                  "replicaset": rejections["replica"], "workload": task.value("deployment")["name"],
                  "historical_message": quota["message"]},
        "prefix_calls": snapshot.calls, "prefix_facts": task.facts, "checks": checks,
        "continuation": ["C", "A", "B"], "initial_slots": [],
        "branches": {"supports": ["quota_values"], "refutes": ["quota_values"]},
    }


def cdea_first(case, budget):
    by_signature = {}
    for check in case["checks"]:
        signature = check["tool"] + ":" + str(sorted(check["arguments"].items()))
        by_signature[signature] = check
    result = choose(set(case["initial_slots"]), [(direction, set(slots)) for direction, slots in case["branches"].items()],
                    [Action(signature, frozenset(check["nominal_slots"])) for signature, check in by_signature.items()],
                    set(), budget, "cdea")
    return by_signature[result]["id"] if result is not None else None


def verify_selector(facts, check, raw):
    pod = facts["pod_candidate"]
    if check["tool"] == "DescribeResource":
        tied, labels = described_pod(raw, facts["namespace"], pod, facts["replicaset"])
        evidence = {"pod": pod, "owner_verified": tied, "labels": labels}
        if not tied or labels is None:
            return "unknown", evidence
        matching = all(labels.get(key) == value for key, value in facts["service_selector"].items())
        return ("refutes" if matching else "supports"), evidence
    if check["tool"] == "GetResources":
        row = rows(raw, ["NAME", "READY", "STATUS"]).get(pod)
        labels = label_map(row[-1]) if row and "LABELS" in raw.splitlines()[0].split() else None
        return "unknown", {"pod": pod, "owner_verified": False, "candidate_labels": labels}
    return "unknown", {"declaration_only": True}


def verify_quota(facts, check, raw):
    name = facts["quota_name"]
    amount = r"(\d+(?:\.\d+)?m?)"
    if check["tool"] == "DescribeResource" and named(raw, facts["namespace"], name):
        match = re.search(r"(?m)^requests\.cpu\s+" + amount + r"\s+" + amount + r"\s*$", raw)
    elif check["tool"] == "GetResources":
        row = rows(raw, ["NAME", "AGE"]).get(name)
        match = re.search(r"\brequests\.cpu:\s*" + amount + "/" + amount + r"(?=[,\s]|$)",
                          " ".join(row or []))
    else:
        match = None
    if not match:
        return "unknown", {"quota": name, "same_scope_current_cpu_values": False}
    used, hard = match.groups()
    requested = facts["cpu_request"]
    exceeds = cpu(used) + cpu(requested) > cpu(hard)
    return ("supports" if exceeds else "refutes"), {
        "quota": name, "namespace": facts["namespace"], "used": used, "request": requested, "hard": hard,
    }


def execute_arm(snapshot, case, first, budget):
    if first is None:
        return {"first": None, "termination": "no_valid_selection", "steps": [], "first_call_decisive": False,
                "within_budget": False, "calls_to_verdict": None, "verdict": "unknown"}
    by_id = {check["id"]: check for check in case["checks"]}
    queue = [first, *[item for item in case["continuation"] if item != first]]
    verify = verify_selector if case["id"].startswith("boutique/service/") else verify_quota
    steps = []
    verdict = "unknown"
    for identifier in queue[:budget]:
        check = by_id[identifier]
        raw = snapshot.call(check["tool"], **check["arguments"])
        call = snapshot.calls[-1]
        evidence = {}
        if call["response_status"] == "observed":
            verdict, evidence = verify(case["facts"], check, raw)
        steps.append({"id": identifier, "call": call, "verified_evidence": evidence, "verdict": verdict})
        if verdict != "unknown":
            break
    decisive = verdict != "unknown"
    return {"first": first, "termination": "local_verdict" if decisive else "budget_or_checks",
            "steps": steps, "first_call_decisive": decisive and len(steps) == 1, "within_budget": decisive,
            "calls_to_verdict": len(steps) if decisive else None, "verdict": verdict}
