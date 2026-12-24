"""Validate and deduplicate observed-scope acquisition actions.

Extracted from the historical claim_review.py. The original check ranking is
preserved as a compatibility policy, separate from the CDEA dependency planner.
"""
from dataclasses import dataclass
import json
import re

from pydantic import ValidationError

from observation_helpers import resource_type, action_key


@dataclass(frozen=True)
class CandidateReadCapability:
    """Optional validator metadata bound to an admitted scope/batch.

    Unknown is the default, not a direct comparator. Only CDEA reads this
    metadata; it gives no authority to verify or accept an explanation.
    """
    label: frozenset
    goal: frozenset
    candidate: str
    condition: str
    scope: tuple
    kind: str
    predicate: str
    validator: str
    basis_refs: tuple


@dataclass(frozen=True)
class Check:
    role: str
    tool: str
    arguments: dict
    read_groups: tuple = ()
    evidence_refs: tuple = ()
    decision_groups: tuple = ()
    condition_groups: tuple = ()
    competition_groups: tuple = ()
    candidate_groups: tuple = ()
    candidate_read_capabilities: tuple = ()

    @property
    def signature(self):
        return f"{self.tool}:{json.dumps(self.arguments, sort_keys=True)}"


def normalized(text):
    return " ".join(text.split())


def validated_arguments(tool, args, registry, namespace):
    if not isinstance(tool, str) or tool not in registry or not isinstance(args, dict):
        return None
    schema = registry[tool].args_schema
    if schema is None:
        return {} if not args else None
    if args.keys() - schema.model_fields.keys() or args.get("namespace", namespace) not in (None, namespace):
        return None
    try:
        values = schema.model_validate(args, strict=True).model_dump(exclude_none=True)
    except ValidationError:
        return None
    if "resource_type" in values:
        values["resource_type"] = resource_type(values)
    # The native DescribeResource wrapper dispatches node and nodes to the
    # same cluster-scoped lookup and discards namespace. Canonicalize only
    # this verified equivalence, preserving required fields in older schemas.
    if tool == "DescribeResource" and values.get("resource_type") in {"node", "nodes"}:
        values["resource_type"] = "nodes"
        field = schema.model_fields.get("namespace")
        if field is not None and not field.is_required():
            values.pop("namespace", None)
    return values


def select_check(checks, ledger, registry):
    """Prefer a novel scoped check with two distinguishable predicted results."""
    from cdea_query_identity import comparison_key,attempted_keys,resource_query_qualified
    prior=attempted_keys(ledger,registry)
    observations = {entry["step"]: step for entry, step in zip(ledger.entries, ledger.steps, strict=True)
                    if entry["status"] == "observed" and resource_query_qualified(ledger,entry["tool"],entry["args"])}
    candidates = []
    for row in checks:
        if not isinstance(row, dict):
            continue
        tool, args, basis = (row.get(key) for key in ("tool", "arguments", "basis"))
        support, challenge = row.get("supports"), row.get("challenges")
        if type(basis) is not int or basis not in observations:
            continue
        if not all(isinstance(item, str) and 5 <= len(item.strip()) <= 180 for item in (support, challenge)):
            continue
        if normalized(support).casefold() == normalized(challenge).casefold():
            continue
        canonical = validated_arguments(tool, args, registry, ledger.namespace)
        semantic_signature=comparison_key(ledger,tool,args,registry)
        if canonical is None or semantic_signature is None or semantic_signature in prior:
            continue
        signature=action_key(tool,canonical)
        name_keys = {"name", "app_name", "service_name", "node_name", "file_path"}
        named = [value for key, value in args.items() if key in name_keys]
        anchor = observations[basis]
        available = json.dumps(anchor.action_input, ensure_ascii=False) + "\n" + anchor.observation
        if any(not isinstance(item, str) or not re.search(r"(?<![\w.-])" + re.escape(item) + r"(?![\w.-])", available)
               for item in named):
            continue
        prior.add(semantic_signature)
        candidates.append((len(named), signature, {"tool": tool, "arguments": args, "basis": basis,
                                                   "supports": support, "challenges": challenge}))
    best = min(candidates, key=lambda item: (-item[0], item[1]), default=None)
    return (best[2] if best else None), [item[2] for item in candidates]

def admitted_checks(offered, ledger, registry, *, gate=select_check,
                    validate=validated_arguments, identity=action_key):
    """Retain the actual admitted wire, not other offers sharing its identity.

    A rejected offer must not inherit another offer's evidence anchor or
    nominal outputs just because its tool and arguments normalize identically.
    """
    offers = [(check, check.wire()) for check in offered]
    _, allowed = gate([wire for _, wire in offers], ledger, registry)
    seen = set()
    result = []
    for check, wire in offers:
        if wire not in allowed:
            continue
        args = validate(check.tool, check.args, registry, ledger.namespace)
        if args is None:
            continue
        from cdea_query_identity import contract_of,comparison_key
        signature=(comparison_key(ledger,check.tool,check.args,registry) if contract_of(ledger,registry) is not None
                   else identity(check.tool,args))
        if signature is None or signature in seen:
            continue
        seen.add(signature)
        result.append((check, args))
    return result


def named_action_pool(admitted):
    """Resolve typed gap names without silently overwriting distinct actions."""
    result = {}
    for check, _ in admitted:
        if check.name in result:
            raise ValueError("Ambiguous typed gap action name: " + check.name)
        result[check.name] = check
    return result
