"""Offline presentation of a bound joint constraint, never an answer or a stop rule."""
from types import SimpleNamespace
import json

from blind_node_review import INSTRUCTION, dump
from cdea_online_state import OnlineLedger
from cdea_placement_contrast import comparisons


def project(body, views):
    """Only display comparisons fully representable by the presented alternatives."""
    ids = {(p["root_cause"]+"@"+p["fault_object"]): p["id"] for p in body["candidates"]}
    if len(ids) != len(body["candidates"]) or len(set(ids.values())) != len(ids):
        return None
    observed = {r["step"] for r in body["observations"] if r["status"] == "observed"}
    if len(views) != 1:
        return None
    view, = views
    rel = view["displayed_relations"]
    refs = set(rel["basis_refs"])
    covers = rel["joint_covers"]
    if (not refs or not refs <= observed or not view["joint_cover_without_singleton"]
            or view["singleton_covers_capture"] or not covers
            or any(len(set(group)) < 2 or not set(group) <= ids.keys() for group in covers)):
        return None
    return dict(observation_steps=sorted(refs), scope="displayed constraints on captured nodes only",
                joint_covers=sorted(sorted(ids[k] for k in group) for group in covers),
                interpretation="Within each set the constraints together block every displayed node. "
                               "No member alone does. Which change initiated the failure is unknown. "
                               "Compare independent change evidence, or abstain if still indistinguishable.")


def rebuild(body, component, rules):
    """Reconstruct from pre-read spans only. Do not read the appended node history or labels."""
    observations = body["observations"]
    namespaces = {r["arguments"].get("namespace") for r in observations if r["arguments"].get("namespace")}
    if len(namespaces) != 1 or len({r["step"] for r in observations}) != len(observations):
        return None
    ledger = OnlineLedger(next(iter(namespaces)), component, rules)
    for row in observations:
        if row["status"] != "observed":
            return None
        raw = ""
        for span in row["spans"]:
            if span["id"] != f'E{row["step"]}.{len(raw)}':
                return None
            raw += span["text"]
        ledger.append(SimpleNamespace(step_id=row["step"], action_name=row["tool"],
                                      action_input=row["arguments"], observation=raw, error=None))
        if ledger.entries[-1]["status"] != "observed":
            return None
    if ledger.state.get("conflicts") or ledger.state.get("conflicting_pods"):
        return None
    return project(body, comparisons(ledger, ledger.evaluated))


def contrast_pair(expanded, events, component, rules):
    """Apply the same pre-read view to both messages or preserve both unchanged."""
    if not all(p.startswith(INSTRUCTION) for p in (expanded, events)):
        raise ValueError("Expected frozen review prompts")
    before, after = (json.loads(p[len(INSTRUCTION):]) for p in (expanded, events))
    if (set(before) != {"question","candidates","observations"}
            or not after["observations"]
            or before != dict(after, observations=after["observations"][:-1])):
        raise ValueError("The two arms differ outside the appended observation")
    comparison = rebuild(before, component, rules)
    if not comparison:
        return expanded, events, None
    first, last = [INSTRUCTION + dump(dict(body, placement_comparison=comparison))
                   for body in (before, after)]
    return first, last, comparison
