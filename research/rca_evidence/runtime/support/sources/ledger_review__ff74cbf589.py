"""Assess covered rank-one claims against observed snapshot evidence."""

from dataclasses import dataclass
import re

from controller import AdmissionInvestigation, Check
from mechanism_evidence import deployment_counts, replica_counts
from run_pilot import label_map


ACCOUNT = "missing_service_account"
ANTI_AFFINITY = "pod_anti_affinity_conflict"
CORDON = "node_cordon_mismatch"


@dataclass(frozen=True)
class Review:
    status: str
    reason: str
    refs: tuple = ()
    checks: tuple = ()


def missing(reason, refs=(), *checks):
    return Review("unknown", reason, refs, checks)


def account_review(ledger, app):
    namespace = ledger.namespace
    dep_ref, deployment = ledger.latest("deployments", name=app)
    describe = lambda kind, name: Check("review", "DescribeResource", {
        "namespace": namespace, "resource_type": kind, "name": name})
    if not deployment:
        return missing("Read the named Deployment to identify its current controller and availability.", (),
                       describe("deployment", app))
    task = AdmissionInvestigation(namespace)
    task.bind_deployment(ledger.raw(dep_ref), app, dep_ref)
    dep = task.value("deployment", {})
    if not dep.get("replica") or not dep.get("account"):
        return missing("The Deployment does not bind a current ReplicaSet and service account.", (dep_ref,))
    ref, replica = ledger.latest("replicasets", name=dep["replica"], owner=f"Deployment/{app}")
    if not replica:
        return missing("Read the active ReplicaSet for the exact creation rejection.", (dep_ref,),
                       describe("replicaset", dep["replica"]))
    task.observe_rejections(ledger.raw(ref), dep["replica"], ref)
    result = task.value("rejections", {})
    count = deployment_counts(dep.get("replicas"))
    replicas = replica_counts(replica.get("replicas"))
    if (result.get("account") and not result.get("quota") and dep["failed_create"] and count
            and count[0] > 0 and count[1:] == (0, 0) and replicas == (0, count[0])):
        return Review("supported", "The active ReplicaSet reports this account rejection and cannot create replicas.",
                      (dep_ref, ref))
    return missing("The observed creation rejection, account and replica state do not establish one blocker.", (dep_ref, ref))


def anti_affinity_selector(manifest, namespace):
    if manifest.get("node_selector"):
        return None
    affinity = manifest.get("affinity") or {}
    if not isinstance(affinity, dict) or affinity.get("nodeAffinity") or affinity.get("podAffinity"):
        return None
    anti = affinity.get("podAntiAffinity") or {}
    terms = anti.get("requiredDuringSchedulingIgnoredDuringExecution") if isinstance(anti, dict) else None
    if not isinstance(terms, list) or len(terms) != 1 or not isinstance(terms[0], dict):
        return None
    term = terms[0]
    if (term.get("topologyKey") != "kubernetes.io/hostname" or term.get("namespaces") not in (None, [], [namespace])
            or any(key in term for key in ("namespaceSelector", "matchLabelKeys", "mismatchLabelKeys"))):
        return None
    selector = term.get("labelSelector")
    if not isinstance(selector, dict):
        return None
    labels, expressions = selector.get("matchLabels"), selector.get("matchExpressions")
    if isinstance(labels, dict) and len(labels) == 1 and not expressions:
        key, value = next(iter(labels.items()))
    elif not labels and isinstance(expressions, list) and len(expressions) == 1 and isinstance(expressions[0], dict):
        expr = expressions[0]
        values = expr.get("values")
        if expr.get("operator") != "In" or not isinstance(values, list) or len(values) != 1:
            return None
        key, value = expr.get("key"), values[0]
    else:
        return None
    if all(isinstance(item, str) and re.fullmatch(r"[\w./-]+", item) for item in (key, value)):
        return f"{key}={value}"
    return None


def scheduler_review(ledger, app, mechanism):
    ref, manifest = ledger.latest("manifest", name=app)
    if manifest is None:
        return missing("Read the named workload manifest to bind the Pod and its hard scheduling rules.", (),
                       Check("review", "GetAppYAML", {"app_name": app}))
    namespace = ledger.namespace
    labels = manifest["selector"]
    pods = ledger.facts("pod")
    active = [item for item in {pod["name"]: (step, pod) for step, pod in pods}.values()
              if isinstance(labels, dict) and labels and item[1]["labels"]
              and all(item[1]["labels"].get(key) == value for key, value in labels.items())
              and item[1]["status"] == "Pending" and item[1]["scheduler_events"]]
    if len(active) != 1:
        return missing("Verify one named Pending Pod matches the workload selector and has a scheduling event.", (ref,))
    pod_ref, pod = active[0]
    event = pod["scheduler_events"][-1]
    refs = (pod_ref, ref)
    cluster_ref, cluster = ledger.latest("cluster")
    if not cluster:
        return missing("Check node eligibility in the captured cluster rather than ranking by event counts.", refs,
                       Check("review", "GetClusterConfiguration", {}))
    refs += (cluster_ref,)
    cordon_taint = "node.kubernetes.io/unschedulable:NoSchedule"
    tolerations = manifest["tolerations"] or []
    if (event["nodes"] != cluster["count"] or any(node.get("status") != "Ready" for node in cluster["nodes"])
            or any(taint != cordon_taint for node in cluster["nodes"] for taint in node["taints"])
            or any(not isinstance(rule, dict) or (rule.get("effect") in (None, "", "NoSchedule")
                   and rule.get("key") in (None, "", "node.kubernetes.io/unschedulable")) for rule in tolerations)):
        return missing("The recorded node state or tolerations leave node eligibility uncertain.", refs)
    eligible = {node["name"] for node in cluster["nodes"] if cordon_taint not in node["taints"]}
    anti_reports = [text for text in event["restrictions"] if "pod anti-affinity" in text.casefold()]
    cordon_reports = [text for text in event["restrictions"] if re.fullmatch(r"\d+ node\(s\) were unschedulable", text)]
    if mechanism == CORDON and not eligible and cordon_reports and event["restrictions"] == cordon_reports:
        return Review("supported", "Every recorded node is cordoned and the event reports only that restriction.", refs)
    selector = anti_affinity_selector(manifest, namespace)
    if (not eligible or not selector or not anti_reports
            or len(anti_reports) + len(cordon_reports) != len(event["restrictions"])):
        return missing("Scheduling evidence leaves an unverified hard rule or competing restriction.", refs)
    matched = [(step, value) for step, value in ledger.facts("selected_pods")
               if label_map(value["selector"]) == label_map(selector)]
    if not matched:
        return missing("Check where Pods matching the hard exclusion rule are actually running.", refs,
                       Check("review", "GetResources", {"namespace": namespace, "resource_type": "pods",
                                                         "label_selector": selector, "output_wide": True}))
    match_ref, placement = matched[-1]
    if not eligible <= set(placement["nodes"]):
        return missing("The observed matching Pods do not establish blocking coverage of eligible nodes.", refs + (match_ref,))
    reason = "Matching Pods occupy every otherwise eligible node under the workload's hard exclusion rule."
    return Review("competing_supported" if mechanism == CORDON else "supported", reason, refs + (match_ref,))


def review(ledger, prediction):
    obj, mechanism = prediction["fault_object"], prediction["root_cause"]
    if mechanism not in {ACCOUNT, ANTI_AFFINITY, CORDON}:
        return Review("uncovered", "The pilot does not have a verification contract for this mechanism.")
    if not obj.startswith("app/") or not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", obj[4:]):
        return missing("The claimed mechanism requires a named application.")
    if mechanism == ACCOUNT:
        return account_review(ledger, obj[4:])
    return scheduler_review(ledger, obj[4:], mechanism)
