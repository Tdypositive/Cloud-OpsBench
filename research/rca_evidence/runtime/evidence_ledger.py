"""Per-incident journal of tool observations, with source-bound evidence views."""

import re

import yaml

from observation_helpers import (
    resource_type, action_key, cluster_snapshot, SCHEDULING_EVENT, REASON_SEPARATOR,
    field, label_map, named, response_status, rows,
)
from ledger import sha


def deployment_manifest(raw, namespace, name):
    try:
        docs = list(yaml.safe_load_all(raw))
    except yaml.YAMLError:
        return None
    matches = [doc for doc in docs if isinstance(doc, dict) and doc.get("kind") == "Deployment"
               and isinstance(doc.get("metadata"), dict) and doc["metadata"].get("name") == name
               and doc["metadata"].get("namespace") == namespace and isinstance(doc.get("spec"), dict)]
    return matches[0]["spec"] if len(matches) == 1 else None


def described_pod(raw):
    labels = re.search(r"(?m)^Labels:[ \t]*(\S[^\n]*)\n((?:[ \t]+[\w./-]+=[^\n]+\n)*)", raw)
    events = []
    for match in SCHEDULING_EVENT.finditer(raw):
        reason = re.split(r"\s+preemption:\s*", match[2], maxsplit=1)[0].strip().rstrip(".")
        events.append({"nodes": int(match[1]), "restrictions": REASON_SEPARATOR.split(reason)})
    return {"status": field(raw, "Status"), "owner": field(raw, "Controlled By"),
            "labels": label_map(",".join(labels[0].split(":", 1)[1].split())) if labels else None,
            "scheduler_events": events}


class EvidenceLedger:
    def __init__(self, namespace, *, query_contract=None):
        if query_contract is not None and query_contract.namespace != namespace:
            raise ValueError('Query contract is bound to a different scope')
        self.query_contract = query_contract
        self.namespace = namespace
        self.steps = []
        self.entries = []
        self.attempted = set()

    def append(self, step):
        args, raw = step.action_input or {}, step.observation or ""
        status = "error" if step.error else response_status(step.observation)
        entry = {"step": step.step_id, "tool": step.action_name, "args": args, "status": status,
                 "error": step.error, "observation_sha256": sha(raw.encode()), "facts": {}}
        self.attempted.add(action_key(step.action_name, args))
        if status == "observed":
            entry["facts"] = self.extract(step.action_name, args, raw)
        self.steps.append(step)
        self.entries.append(entry)

    def extract(self, tool, args, raw):
        from cdea_query_identity import scoped_kind,resource_query_qualified
        if not resource_query_qualified(self,tool,args):
            return {}
        name, kind = args.get("name"), scoped_kind(self,tool,args,{"replicasets","deployments"})
        if tool == "GetClusterConfiguration":
            return {"cluster": cluster_snapshot(raw)}
        if tool == "GetAppYAML" and args.get("app_name"):
            spec = deployment_manifest(raw, self.namespace, args["app_name"])
            if spec is None:
                return {}
            template = (spec.get("template") or {}).get("spec") or {}
            selector = (spec.get("selector") or {}).get("matchLabels")
            # Keep only verification fields, not the rest of the workload configuration.
            return {"manifest": {"name": args["app_name"], "selector": selector, "replicas": spec.get("replicas"),
                                 "affinity": template.get("affinity"), "node_selector": template.get("nodeSelector"),
                                 "tolerations": template.get("tolerations")}}
        if args.get("namespace") != self.namespace:
            return {}
        if tool == "DescribeResource" and name and named(raw, self.namespace, name):
            if kind == "pods":
                return {"pod": described_pod(raw) | {"name": name}}
            if kind in {"deployments", "replicasets"}:
                return {kind: {"name": name, "owner": field(raw, "Controlled By"),
                               "replicas": field(raw, "Replicas"), "selector": label_map(field(raw, "Selector")),
                               "active_replica": field(raw, "NewReplicaSet").split()[:1]}}
        if tool == "GetResources" and kind == "pods" and args.get("label_selector"):
            table = rows(raw, ["NAME", "READY", "STATUS", "RESTARTS", "AGE", "IP", "NODE"])
            if table and all(len(parts) >= 7 for parts in table.values()):
                return {"selected_pods": {"selector": args["label_selector"],
                                          "nodes": sorted({parts[6] for parts in table.values()
                                                           if parts[2] == "Running" and parts[6] != "<none>"})}}
        return {}

    def facts(self, kind):
        return [(entry["step"], value) for entry in self.entries if (value := entry["facts"].get(kind)) is not None]

    def latest(self, kind, **identity):
        return next(((ref, value) for ref, value in reversed(self.facts(kind))
                     if all(value.get(key) == item for key, item in identity.items())), (None, None))

    def raw(self, reference):
        return next(step.observation for step in self.steps if step.step_id == reference)
