"""Offline CDEA context prototype. Reads only an existing snapshot ledger and gap offer."""
from collections import defaultdict
import json

from asrs_scheduling import CORDON, SELECTOR, event_counts
from cdea_candidate_sets import usable_refs
from cdea_node_probe import node_history
from observation_helpers import resource_type

MARKER = "\n\n## Evidence to compare (unranked)\n"
LIMIT = ("These local mechanisms may coexist. Step references support scope and mechanism "
         "only. Compare incident linkage separately. Omission does not exclude other causes.")


def pending(ledger, offer, valid):
    """A scheduling event permits a question, never an inferred workload binding."""
    if not offer or offer.get("goals") != ["owner_binding"]:
        return None
    check = offer["check"]
    args, basis = check["arguments"], check["basis"]
    refs = set(offer["refs"])
    pod = dict(ledger.facts("pod")).get(basis)
    if (check["tool"] != "DescribeResource" or resource_type(args) != "replicasets"
            or args.get("namespace") != ledger.namespace or not args.get("name")
            or not pod or pod["status"] != "Pending" or basis not in refs or not refs <= valid
            or pod.get("owner") != "ReplicaSet/" + args["name"]):
        return None
    events = pod.get("scheduler_events") or []
    clusters = [obj for i, obj in ledger.facts("cluster") if i in refs and obj]
    if (not events or any(x != events[0] for x in events) or len(clusters) != 1
            or events[0]["nodes"] != clusters[0]["count"]):
        return None
    counts, _, unknown = event_counts(events[0]["restrictions"])
    if unknown or len(counts) < 2:
        return None
    names = sorted("node_affinity_or_selector" if k == SELECTOR else k for k in counts)
    return dict(kind="binding_question", pod=pod["name"], scheduler_reasons=names,
                event_step=basis, refs=sorted(refs),
                purpose="Check the ReplicaSet owner before pairing these scheduler reasons with "
                        "a workload. This does not identify the initiating change.")


def member(candidate, info, valid):
    """Do not promote drafts, hints, contradicted hypotheses or incomplete positive sources."""
    if (candidate.scope != "snapshot" or info.get("candidate_source") != "observed"
            or info.get("candidate") != candidate.identity
            or any(candidate.conditions.get(k) != "supported" for k in "BM")
            or any(candidate.conditions.get(k) != "unknown" for k in "LX")):
        return None
    cause, _, target = candidate.identity.partition("@")
    if not cause or not target or "@" in target:
        return None
    refs = {}
    for k in "BMLX":
        finding = info.get("conditions", {}).get(k, {})
        positive = finding.get("positive") or []
        if (finding.get("verdict") != candidate.conditions[k] or finding.get("negative")
                or finding.get("source_conflicts") or any(type(x) is not int or x not in valid for x in positive)
                or bool(positive) != (k in "BM")):
            return None
        if positive:
            refs[k] = sorted(set(positive))
    return dict(target=target, mechanism=cause, scope_steps=refs["B"], mechanism_steps=refs["M"])


def transition(ledger, info, valid):
    """Only compare the same, uniquely witnessed node. Keep reverse/ambiguous events explicit."""
    nodes = info.get("displayed_removal_witnesses", {}).get(CORDON) or []
    domain = info.get("captured_placement_predicates") or {}
    if (len(nodes) != 1 or nodes[0] not in domain.get("blocked", {}).get(CORDON, [])
            or nodes[0] not in domain.get("nodes", []) or not domain.get("refs")
            or not set(domain["refs"]) <= valid):
        return None
    name = nodes[0]
    reads = [e for e in ledger.entries if e["tool"] == "DescribeResource"
             and resource_type(e["args"]) in ("nodes", "node") and e["args"].get("name") == name]
    if len(reads) != 1 or reads[0]["step"] not in valid:
        return None
    step = reads[0]["step"]
    status = node_history(ledger.raw(step), name)["status"]
    if status in ("unavailable", "identity_unverified"):
        return None
    return dict(observed_node=name, step=step, direction=status,
                binding_steps=sorted(domain["refs"]),
                limit="Node history alone cannot identify the affected workload or prove timing at failure.")


def project(ledger, offer=None):
    """Emit a pending question or one unambiguous open competition, never a winning candidate."""
    if (ledger.state.get("conflicts") or ledger.state.get("conflicting_pods")
            or any("conflict" in c.conditions.values() for c, _ in ledger.evaluated)):
        return None
    valid = {i for i in usable_refs(ledger) if i > 0}
    if offer and offer.get("goals") == ["owner_binding"]:
        return pending(ledger, offer, valid)
    groups = defaultdict(dict)
    for candidate, info in ledger.evaluated:
        scope = info.get("competition_scope_key")
        if (not isinstance(scope, (list, tuple)) or not scope
                or not all(isinstance(s, str) and s for s in scope)):
            continue
        item = member(candidate, info, valid)
        if not item:
            continue
        group = groups[tuple(scope)]
        if candidate.identity in group:
            return None
        group[candidate.identity] = (item, info)
    groups = [v for v in groups.values() if len(v) >= 2]
    if len(groups) != 1:
        return None
    group, = groups
    members = [group[key][0] for key in sorted(group)]
    event = [transition(ledger, info, valid) for item, info in group.values()
             if item["mechanism"] == CORDON and info.get("validator") == "snapshot_scheduling"]
    refs = {i for item in members for k in ("scope_steps", "mechanism_steps") for i in item[k]}
    packet = dict(kind="comparison", candidates=members, limit=LIMIT)
    if len(event) == 1 and event[0]:
        packet["history"] = event[0]
        refs.update(event[0]["binding_steps"])
        refs.add(event[0]["step"])
    return dict(packet, refs=sorted(refs))


def render(packet):
    return MARKER + json.dumps(packet, sort_keys=True, separators=(",", ":")) if packet else ""


def advance(ledger, history, advice, records):
    """Follow a fresh observation or carry once across a proven symptom selection."""
    if not history:
        return ""
    last = history[-1]
    prev = records[-1] if records else {}
    packet, reason = None, "silent"
    if (last.action_type == "tool" and not last.error and ledger.entries
            and ledger.entries[-1]["step"] == last.step_id and last.step_id in usable_refs(ledger)):
        current = project(ledger, advice.get("packet"))
        if current and last.step_id in current["refs"]:
            if not any(row["packet"] == current for row in records):
                packet, reason = current, current["kind"]
    elif (last.action_type == "internal" and last.action_name == "SelectSymptom"
          and not last.error and prev.get("reason") in ("binding_question", "comparison")
          and prev["request"] == last.step_id and render(prev["packet"]) in last.prompt):
        packet, reason = prev["packet"], "carry"
    records.append(dict(request=last.step_id+1, reason=reason, packet=packet))
    return render(packet)
