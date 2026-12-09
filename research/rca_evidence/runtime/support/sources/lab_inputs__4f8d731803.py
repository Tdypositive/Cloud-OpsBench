"""Project raw, time-bounded Kubernetes observations into the same lab tool interface."""

from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
OUTAGE = HERE.parent / "v3.1调度停机恢复真实证据"
HANDOFF = HERE.parent / "v3.1调度接替真实证据"
sys.path[:0] = [str(OUTAGE), str(HANDOFF)]

from verify_outage import runtime_members
from verify_handoff import load, require, scheduling_evidence, sha


CASES = {"s01": OUTAGE / "results/o20261207a", "s02": HANDOFF / "results/h20261207b"}
PROFILE = "default-scheduler"
COMPONENT = "kube-scheduler"
FUNCTION = "default_pod_scheduling"


def topology(complete, nodes):
    return {"component_topology": [{"component": COMPONENT, "function": FUNCTION, "complete": complete,
                                    "providers": [{"node": node, "serving": serving} for node, serving in nodes.items()]}]}


def runtime_view(member, alias, digest):
    return {"node": alias, "component": COMPONENT, "state": "running" if member else "stopped", "source_receipt": digest}


def prepare_case(case):
    folder = CASES[case]
    sources = {}

    def read(name):
        path = folder / (name + ".json")
        sources[str(path)] = sha(path.read_bytes())
        return load(path), sources[str(path)]

    plan, _ = read("plan")
    names = dict(zip(plan["members"], ("control-a", "control-b", "control-c"), strict=True))
    if case == "s01":
        before, _ = read("before")
        runtime, states_sha = read("before-restart")
        state, probe_sha = read("pending-last")
        initial = runtime_members(before["runtime"], plan)
        members = runtime_members(runtime, plan)
        require(set(names) == {item["metadata"]["name"] for item in before["nodes"]["items"]}
                and all(row["state"]["Running"] for row in initial.values()), "Deployment census is not complete")
        providers = {names[node]: None for node, row in members.items() if not row["disable_scheduler"]}
        runtime_view_by_name = {names[node]: runtime_view(row["state"]["Running"], names[node], states_sha)
                                for node, row in members.items() if not row["disable_scheduler"]}
        deployment = topology(True, providers)
        assignment_reporter = None
    else:
        stopped, states_sha = read("stopped")
        state, probe_sha = read("after")
        created, _ = read("after-created")
        requested, _ = read("after-input")
        proof = scheduling_evidence(state, created, requested, plan)
        require(proof is not None and proof["node"] != stopped["node"], "No serving replacement established")
        observed = {row["name"]: row["state"]["Running"] for row in state["members"]}
        require(observed[stopped["node"]] is False and observed[proof["node"]] is True, "Invalid provider runtime evidence")
        original, replacement = names[stopped["node"]], names[proof["node"]]
        deployment = topology(False, {original: None, replacement: True})
        runtime_view_by_name = {original: runtime_view(False, original, states_sha),
                                replacement: runtime_view(True, replacement, probe_sha)}
        assignment_reporter = replacement
        state = state | {"lease": state["lease_after"]}
    pod = state["pod"]
    assigned = pod["spec"].get("nodeName")
    return {"cluster": deployment, "runtime": runtime_view_by_name,
            "probe": {"pod": "workload-probe", "uid": pod["metadata"]["uid"], "scheduler": PROFILE,
                      "phase": pod["status"]["phase"], "assigned_node": names[assigned] if assigned else None,
                      "scheduled_event_for_same_uid_reporter": assignment_reporter, "source_receipt": probe_sha},
            "lease": {"lease": "kube-system/kube-scheduler",
                      "recorded_holder": names[state["lease"]["spec"]["holderIdentity"].partition("_")[0]],
                      "renew_time": state["lease"]["spec"]["renewTime"],
                      "lease_duration_seconds": state["lease"]["spec"]["leaseDurationSeconds"],
                      "probe_observed_utc": state.get("finished_utc"), "source_receipt": probe_sha},
            "raw_inputs": sources}
