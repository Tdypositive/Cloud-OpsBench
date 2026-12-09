"""Check selector claims and stop on a grounded joint placement diagnosis."""

from dataclasses import replace

from claim_review import select_check
from numbered_integration import NumberedReviewHooks
from placement_readout import assess_with_placement_readout
from run_pilot import label_map
from run_v210 import DEFAULT_TOOL_LIMIT
from scope_gate import CORDON, ScopeFinding, displayed_values


SELECTOR = "node_selector_mismatch"


def selector_finding(ledger, candidate):
    scope = "captured_pod_node_selector"
    obj = candidate["fault_object"]
    if not obj.startswith("app/") or not obj[4:]:
        return ScopeFinding("unresolved", scope, "The selector claim requires a named application.")
    pods = {pod["name"]: (ref, pod) for ref, pod in ledger.facts("pod")}
    active = [(ref, pod) for ref, pod in pods.values() if (pod["labels"] or {}).get("app") == obj[4:]
              and pod["status"] == "Pending" and pod["scheduler_events"]]
    if len(active) != 1:
        return ScopeFinding("unresolved", scope, "No single observed Pending Pod matches this application's claim.")
    pod_ref, pod = active[0]
    cluster_ref, cluster = ledger.latest("cluster")
    if not cluster:
        return ScopeFinding("unresolved", scope, "Read the node inventory against this Pod's observed selector.", (pod_ref,),
                            {"suggested_tool": "GetClusterConfiguration"})
    refs = (pod_ref, cluster_ref)
    events = pod["scheduler_events"]
    if (not cluster["nodes"] or events[-1]["nodes"] != cluster["count"] or any(event != events[-1] for event in events)):
        return ScopeFinding("unresolved", scope, "Scheduling observations do not match one complete node inventory.", refs)
    values = displayed_values(ledger.raw(pod_ref), "Node-Selectors")
    selector = label_map(",".join(values)) if values else None
    if not selector or "affinity/selector" not in " ".join(events[-1]["restrictions"]).casefold():
        return ScopeFinding("unresolved", scope, "An explicit selector and its corresponding failure event are required.", refs)
    matching = sorted(node["name"] for node in cluster["nodes"]
                      if all(node["labels"].get(key) == value for key, value in selector.items()))
    details = {"pod": pod["name"], "selector": selector, "matching_nodes": matching,
               "node_inventory": sorted(node["name"] for node in cluster["nodes"])}
    if not matching:
        return ScopeFinding("supported", scope, "No recorded node satisfies this Pod's explicit selector.", refs, details)

    placement = assess_with_placement_readout(ledger, candidate | {"root_cause": CORDON})
    details.update(placement.details)
    readout = placement.details.get("placement_readout", {})
    witnesses = readout.get("minimal_blocker_sets", [])
    if witnesses:
        details["verified_single_blockers"] = [witness[0] for witness in witnesses if len(witness) == 1]
        return ScopeFinding("competing", scope, "At least one node matches the selector. Verified other constraints block the matching nodes; reconsider the claimed selector mismatch.", refs, details)
    return ScopeFinding("unresolved", scope, "At least one node matches the observed selector, so the selector alone does not explain the failure.", refs, details)


def assess_selector_and_placement(ledger, candidate):
    return selector_finding(ledger, candidate) if candidate["root_cause"] == SELECTOR else assess_with_placement_readout(ledger, candidate)


def joint_readout(scope):
    if not scope or scope["status"] != "competing":
        return None
    readout = scope["details"].get("placement_readout")
    if not readout:
        return None
    witnesses = readout["minimal_blocker_sets"]
    return readout if witnesses and all(len(witness) > 1 for witness in witnesses) else None


def differentiating_check(check, namespace, application):
    args = check["arguments"]
    if check["tool"] == "GetAppYAML":
        return args.get("app_name") == application
    return (check["tool"] == "GetResources" and args.get("resource_type") in ("event", "events")
            and args.get("namespace", namespace) == namespace)


class SelectorJointReviewHooks(NumberedReviewHooks):
    def __init__(self, *args, review_model=None):
        super().__init__(*args, review_model=review_model, scope_assessor=assess_selector_and_placement)

    def hold(self, state, step, event, decision, reason):
        joint = joint_readout(event.get("scope_finding"))
        if not joint or decision not in ("continue", "abstain"):
            return super().hold(state, step, event, decision, reason)

        obj = event["lead_candidate"]["fault_object"]
        checks = [check for check in event.get("valid_checks", ())
                  if differentiating_check(check, self.ledger.namespace, obj.removeprefix("app/"))]
        selected, available = select_check(checks, self.ledger, self.registry)
        event["joint_diagnosis"] = joint
        event["differentiating_checks"] = available
        if decision == "continue" and selected and self.tools.calls < DEFAULT_TOOL_LIMIT and self.agent.remaining >= 3:
            event["selected_check"] = self.pending["selected_check"] = selected
            return super().hold(state, step, event, decision, reason)
        self.pending = None
        event["selected_check"] = None
        event["terminal_reason"] = "joint_blocking_without_further_discriminating_step"
        return super().hold(state, step, event, "abstain",
                            "Stop with the verified joint blocking diagnosis. A single initiating cause remains unverified.")
