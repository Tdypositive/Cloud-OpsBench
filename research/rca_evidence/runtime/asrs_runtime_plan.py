"""Plan against the request-window registry, without inventing rival observations.

The archived quota adapter exposes request and admission receipts only. This
module is a shadow planner: nominal actions do not certify conditions, and the
frozen execution/stop policy remains unchanged.
"""
import json

from asrs_gaps import gaps, plan
from asrs_receipts import scoped_requests
from cdea import Action


def registered_plan(ledger, quota, registry, finding, details, remaining, *,
                    select_check, validated_arguments, action_key):
    goals = gaps(details)
    targets = {goal.slot for goal in goals}
    conditions = details['conditions']
    anchor = all(len(quota.only(ledger, tool)) == 1
                 for tool in ('ReadReport', 'ReadObservedBackend'))
    # Only these two archived read checks are qualified for this route. Neither
    # reads a full quota inventory, ServiceAccount state, or independent source.
    sources = {
        'verify:condition:B': (quota.REQUEST_TOOL, quota.ATTEMPT_TOOL),
        'verify:condition:M': (quota.ATTEMPT_TOOL,),
        'verify:condition:L': (quota.REQUEST_TOOL, quota.ATTEMPT_TOOL),
    }
    request_ready = len(scoped_requests(ledger, quota)[2]) == 1 and not any(
        issue == 'conflicting_request_receipts' for issue in details['issues'])
    admission_ready = conditions['M']['verdict'] == 'supported'
    actions, wires = [], {}
    if anchor and any(slot in sources for slot in targets):
        offered = quota.read_checks(ledger, finding)
        _, admissible = select_check([check.wire() for check in offered], ledger, registry)
        allowed = {action_key(row['tool'], validated_arguments(row['tool'], row['arguments'], registry, ledger.namespace))
                   for row in admissible}
        for check in offered:
            if check.tool not in (quota.REQUEST_TOOL, quota.ATTEMPT_TOOL):
                continue
            args = validated_arguments(check.tool, check.args, registry, ledger.namespace)
            if args is None or action_key(check.tool, args) not in allowed:
                continue
            # B/L need both sides of the request-to-admission path. The request
            # can also refute L, but do not promise that its outcome is success.
            outputs = set()
            if check.tool == quota.ATTEMPT_TOOL:
                outputs.add('verify:condition:M')
                if request_ready:
                    outputs.update(('verify:condition:B', 'verify:condition:L'))
            elif admission_ready:
                outputs.update(('verify:condition:B', 'verify:condition:L'))
            outputs &= targets
            if not outputs:
                continue
            signature = json.dumps([check.tool, args], sort_keys=True, ensure_ascii=False)
            if signature in wires:
                continue
            wires[signature] = {'tool': check.tool, 'arguments': args, 'nominal_goals': sorted(outputs)}
            actions.append(Action(signature, frozenset(outputs)))
    decision = plan(goals, (), actions, (), remaining)
    availability = []
    for goal in goals:
        declared = [tool for tool in sources.get(goal.slot, ()) if tool in registry]
        candidates = [key for key, wire in wires.items() if goal.slot in wire['nominal_goals']]
        if not declared:
            status = 'no_qualified_registered_source'
        elif not anchor:
            status = 'report_backend_anchor_required'
        elif not candidates:
            status = 'no_admissible_scoped_action'
        else:
            status = 'nominal_action_available'
        availability.append({'slot': goal.slot, 'kind': goal.kind, 'status': status,
                             'registered_sources': declared, 'actions': candidates})
    return {'mode': 'shadow', 'availability': availability, 'decision': decision,
            'selected_action': wires.get(decision['selected'])}
