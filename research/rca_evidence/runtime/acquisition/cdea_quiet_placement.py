"""Opt-in, evidence-only placement check. No Submit hook, candidate ranking or ASRS."""
import json

from asrs_scheduling import (CORDON, SELECTOR, TAINT, CORDON_TAINT, event_counts,
                             observed_rows)
from cdea_actions import select_check
from cdea_online_state import OnlineLedger
from cdea_node_probe import exclusive_cordon, opportunity, node_history
from observation_helpers import cluster_snapshot, label_map, resource_type
from placement_observations import displayed_values, parse_node_taints, parse_tolerations, tolerated

POLICY = "quiet_placement_v1"
RETENTION_POLICY = "quiet_placement_after_symptom_v1"
MARKER = "\n\n## Captured placement evidence\n"


class PlacementLedger(OnlineLedger):
    require_full_placement_domain = True


def mixed_domain(pod, raw, cluster):
    """Cheap admission screen using observed Pod and inventory, before any owner read."""
    events = pod.get("scheduler_events") or []
    if (not cluster or not events or pod.get("status") != "Pending"
            or any(e != events[-1] for e in events) or events[-1]["nodes"] != cluster["count"]):
        return None
    counts, _, unknown = event_counts(events[-1]["restrictions"])
    if unknown or CORDON not in counts or not set(counts) & {SELECTOR, TAINT}:
        return None
    fields = displayed_values(raw, "Node-Selectors")
    selector = label_map(",".join(fields)) if fields else ({} if fields == [] else None)
    tolerations = parse_tolerations(raw)
    if selector is None or tolerations is None:
        return None
    domain, disabled, others = set(), set(), set()
    for node in cluster["nodes"]:
        name = node["name"]
        taints = parse_node_taints(node["taints"])
        if node.get("status") != "Ready" or taints is None:
            return None
        domain.add(name)
        if any(node["labels"].get(k) != v for k,v in selector.items()):
            others.add(name)
        for k,v,e in taints:
            if e in ("NoSchedule","NoExecute") and not tolerated((k,v,e), tolerations):
                target = disabled if k == CORDON_TAINT and e == "NoSchedule" else others
                target.add(name)
    if len(disabled) != counts[CORDON]:
        return None
    return exclusive_cordon(domain, disabled, others)


def owner_read(ledger, registry):
    inventories = [(e["step"],raw) for e,raw in observed_rows(ledger)
                   if e["tool"] == "GetClusterConfiguration"]
    if len(inventories) != 1:
        return None
    cluster = cluster_snapshot(inventories[0][1])
    pods = dict(ledger.facts("pod"))
    options = []
    for c,info in ledger.evaluated:
        if c.identity.partition("@")[0] != CORDON or info.get("next_check_obligations") != ["B"]:
            continue
        for offer in info.get("next_checks", []):
            ref = offer["basis"]
            if (resource_type(offer["arguments"]) == "replicasets" and ref in pods
                    and mixed_domain(pods[ref], ledger.raw(ref), cluster)):
                options.append(offer)
    return select_check(options, ledger, registry)[0] if len(options) == 1 else None


def read(acquisition, source, wire, remaining_models):
    record = dict(trigger=POLICY, source_step=source, allow_placement_continuation=False)
    acquisition.records.append(record)
    result = acquisition._dispatch(record, remaining_models, wire)
    if not result:
        return None
    record.update(status=result["status"],read=result)
    entry = result.get("receipt")
    if entry and entry["status"] == "observed" and not entry.get("error"):
        return entry
    return None


def scoped_witness(ledger, plan):
    for candidate, info in ledger.evaluated:
        cause, _, target = candidate.identity.partition("@")
        if (cause == CORDON and list(info.get("competition_scope_key") or ()) == plan["scope"]
                and all(candidate.conditions[k] == "supported" for k in "BM")
                and all(candidate.conditions[k] == "unknown" for k in "LX")
                and info.get("displayed_removal_witnesses", {}).get(CORDON) == [plan["node"]]):
            return target, info
    return None


def material(ledger, plan, entry):
    """Bind location to the affected application, and distinguish snapshot from change."""
    if not entry:
        return None
    history = node_history(ledger.raw(entry["step"]),plan["node"])
    if history["status"] != "toward_disabled":
        return None
    witness = scoped_witness(ledger, plan)
    if not witness:
        return None
    target, info = witness
    checks = info["captured_placement_predicates"]
    return dict(affected_workload=target, pending_pod=info["pod"],
                node_observed=plan["node"], source_steps=plan["refs"]+[entry["step"]],
                captured_nodes=checks["nodes"], blocked_by=checks["blocked"],
                clear_after_removing_one_displayed_constraint=info["displayed_removal_witnesses"],
                node_transition=history, initiating_change="unknown")


def render(packet):
    if not packet:
        return ""
    return (MARKER + json.dumps(packet,ensure_ascii=False,sort_keys=True,separators=(",",":")) +
            "\nCompare mechanisms for the affected workload. The node is the location of a "
            "state change. Smaller displayed event ages are more recent. Removing one constraint "
            "tests only the displayed predicates. Timing relative to the failure and actual "
            "recovery remain unverified.")


def advance(acquisition, history, remaining_models):
    ledger = acquisition.ledger
    if (not history or not ledger.entries or history[-1].step_id != ledger.entries[-1]["step"]
            or ledger.state.get("conflicts") or ledger.state.get("conflicting_pods")
            or ledger.entries[-1]["status"] != "observed"):
        return ""
    source = history[-1].step_id
    wire = owner_read(ledger, acquisition.registry)
    if wire and not read(acquisition, source, wire, remaining_models):
        return ""
    plan = opportunity(ledger, acquisition.registry)
    if not plan or not scoped_witness(ledger, plan):
        return ""
    entry = read(acquisition, source, plan["wire"], remaining_models)
    packet = material(ledger, plan, entry)
    if packet:
        acquisition.records[-1]["packet"] = packet
    return render(packet)


def after_symptom(history, records, prompt):
    """Project one previously delivered packet across one successful internal step."""
    if not history or not records or MARKER in prompt:
        return ""
    last = history[-1]
    record = records[-1]
    if (last.action_type != "internal" or last.action_name != "SelectSymptom" or last.error
            or record.get("trigger") != POLICY or not record.get("packet")
            or record.get("source_step") != last.step_id - 1):
        return ""
    packet = render(record["packet"])
    if last.prompt.count(MARKER) != 1 or packet not in last.prompt:
        return ""
    return packet


def verify(trace, advice, *, retain_after_symptom=False):
    packets = {}
    for row in advice:
        if row.get("trigger") != POLICY:
            raise ValueError("Unexpected acquisition in quiet mode")
        if row.get("packet"):
            ref = row["source_step"]+1
            if ref in packets:
                raise ValueError("Duplicate placement notice")
            packets[ref] = render(row["packet"])
    carry = ""
    for step in trace["steps"]:
        prompt = step["prompt"]
        block = packets.pop(step["step_id"], "")
        if block and carry:
            raise ValueError("Unexpected acquisition across internal step")
        expected = block or carry
        if prompt.count(MARKER) != int(bool(expected)) or expected not in prompt:
            raise ValueError("Unbound placement notice")
        carry = (block if retain_after_symptom and step.get("action_type") == "internal"
                 and step.get("action_name") == "SelectSymptom" and not step.get("error") else "")
    if packets:
        raise ValueError("Missing placement request")
