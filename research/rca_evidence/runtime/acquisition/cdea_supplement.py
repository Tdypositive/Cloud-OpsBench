"""Optional standalone CDEA read between a native tool receipt and the next prompt."""
import json
from types import SimpleNamespace

from cdea_actions import select_check, validated_arguments
from cdea_candidate_sets import usable_refs
from cdea_priority import direct_pool
from observation_helpers import field, named, response_status

MARKER = "\n\n## CDEA supplemental tool receipts (observations only)\n"
POLICY = "direct_supplement_v1"
SELECTIVE_POLICY = "scoped_joint_impact_v1"


def canonical(tool, args, registry, namespace):
    values = validated_arguments(tool, args, registry, namespace)
    if values is None:
        return None
    if "resource_type" in values:
        from tools.snapshot import normalize_resource_type
        kind = normalize_resource_type(values["resource_type"])
        if not kind or (kind != "nodes" and values.get("namespace") != namespace):
            return None
        values["resource_type"] = kind
        if kind == "nodes":
            values.pop("namespace", None)
    return tool, json.dumps(values, sort_keys=True)


def choose(ledger, registry):
    snapshot = ledger.gap_history.snapshot()
    attempted = {canonical(e["tool"], e["args"], registry, ledger.namespace)
                 for e in ledger.entries}
    valid = usable_refs(ledger)
    rejected = set()

    def key(wire):
        key = canonical(wire["tool"], wire["arguments"], registry, ledger.namespace)
        if key is None or wire["basis"] not in valid:
            rejected.add("invalid_basis_or_arguments")
            return None
        if key in attempted:
            rejected.add("already_attempted")
            return None
        if select_check([wire], ledger, registry)[0] != wire:
            rejected.add("not_admitted")
            return None
        return key

    # Use current validated propositions only. No priority tie-breaking.
    pool = direct_pool(snapshot, key, attempted)
    if pool["excluded_scopes"] or len(pool["rows"]) > 1:
        return None, "ambiguous"
    if not pool["rows"]:
        if rejected:
            return None, sorted(rejected)[0]
        if any(r["status"] == "blocked" for r in snapshot):
            return None, "missing_parameters"
        return None, "no_actionable_direct_gap"
    return pool["rows"][0], "selected"


def scoped(tool, args, raw):
    if tool == "DescribeResource":
        if args["resource_type"] == "nodes":
            return field(raw, "Name") == args["name"]
        return named(raw, args["namespace"], args["name"])
    if tool == "GetResources" and args.get("name"):
        rows = [s.split() for s in raw.splitlines() if s.strip()]
        return len(rows) == 2 and rows[0][0] == "NAME" and rows[1][0] == args["name"]
    return True


def resolved(targets, snapshot, ref):
    wanted = {(t["candidate"], tuple(t["scope"]), t["axis"]) for t in targets}
    return [dict(candidate=r["candidate"], scope=r["scope"], axis=r["axis"], verdict=r["verdict"])
            for r in snapshot if r["status"] == "resolved" and ref in r["refs"]
            and (r["candidate"], tuple(r["scope"]), r["axis"]) in wanted]


def expected_impact(choice, snapshot):
    """An observed candidate one check from joint support or a grounded link.

    Keep all qualifying targets of the same admitted read. No inference from
    missing data, no rank guessed from candidate names or iteration order.
    """
    state = {(r["candidate"], tuple(r["scope"]), r["axis"]): r for r in snapshot}
    result = []
    for target, wire in zip(choice["targets"], choice["checks"], strict=True):
        name, scope, axis = target["candidate"], tuple(target["scope"]), target["axis"]
        row = state.get((name, scope, axis))
        if (not scope or not row or row["status"] != "actionable" or
                row["verdict"] != "unknown" or wire not in row["checks"]):
            continue
        needed = {"B": "M", "M": "B", "L": "BM"}.get(axis)
        if not needed:
            continue
        proof = {a: state.get((name, scope, a), {}) for a in needed}
        if not all(r.get("status") == "resolved" and r.get("verdict") == "supported"
                   and r.get("refs") for r in proof.values()):
            continue
        result.append(dict(candidate=name, scope=list(scope), axis=axis,
                           prerequisites={a:r["refs"] for a,r in proof.items()},
                           supports=wire["supports"], challenges=wire["challenges"],
                           decision="local_link" if axis == "L" else "joint_object_mechanism"))
    return result


class Supplements:
    def __init__(self, *, selective=False):
        self.selective = selective
        self.events = []
        self.receipts = []
        self.steps = []

    def after_native(self, acquisition, last, original, format_step):
        if last.action_type != "tool":
            return
        if self.events and last.step_id <= self.events[-1]["native"]:
            return
        event = self.plan(acquisition, last, original, format_step)
        self.events.append(event)
        if event["reason"] != "selected":
            return
        ledger, registry = acquisition.ledger, acquisition.registry
        tool, args = event["tool"], event["arguments"]
        # The shared executor alone enforces the run limit. A denial is not evidence.
        before = acquisition.tools.calls
        result = acquisition.tools.execute(tool, args)
        if acquisition.tools.calls == before:
            event.update(reason="execution_limit")
            return
        raw, error = result.get("observation"), result.get("error")
        if not error and response_status(raw) == "observed" and not scoped(tool, args, raw):
            error = "Supplemental receipt outside requested scope"
        ref = -last.step_id
        step = SimpleNamespace(step_id=ref, action_type="tool", action_name=tool,
                               action_input=args, observation=raw, error=error, prompt="")
        ledger.append(step)
        ledger.gap_history.observe(ledger, registry, supplemental=True)
        status = ledger.entries[-1]["status"]
        closed = resolved(event["targets"], ledger.gap_history.snapshot(), ref) if status == "observed" else []
        event.update(charged=True, ref=ref, reason=status, resolved=closed)
        self.steps.append(step)
        self.receipts.append(dict(ref=ref, after_native=last.step_id, tool=tool, arguments=args,
                                  status=status, error=error, observation=raw))

    def plan(self, acquisition, last, original, format_step):
        """Freeze admission before any read. Called only for a native tool."""
        event = dict(native=last.step_id, request=last.step_id + 1, charged=False)
        ledger, registry = acquisition.ledger, acquisition.registry
        if (last.error or not ledger.entries or ledger.entries[-1]["step"] != last.step_id
                or ledger.entries[-1]["status"] != "observed"):
            event.update(reason="no_observation")
            return event
        if ledger.actions[-1]["delta"]["kind"] == "repeat":
            event.update(reason="unchanged_native_receipt")
            return event
        if format_step(last) not in original:
            event.update(reason="native_not_visible")
            return event
        advice = acquisition.records[-1]
        if advice["reason"] != "no_admissible_check" or advice["packet"] or advice["frontier"]:
            event.update(reason="defer_to_v3")
            return event
        choice, reason = choose(ledger, registry)
        event.update(reason=reason)
        if not choice:
            return event
        tool, encoded = choice["key"]
        args = json.loads(encoded)
        event.update(tool=tool, arguments=args, checks=choice["checks"], targets=choice["targets"])
        if self.selective:
            event["expected"] = expected_impact(choice, ledger.gap_history.snapshot())
            if not event["expected"]:
                event.update(reason="no_grounded_joint_or_link_change")
        return event

    def render(self):
        if not self.receipts:
            return ""
        return MARKER + json.dumps(self.receipts, ensure_ascii=False, separators=(",", ":"))
