"""Resolve reviewer disagreement using verified placement, within one snapshot."""

from dataclasses import asdict

from selector_joint_policy import SELECTOR, SelectorJointReviewHooks, assess_selector_and_placement


def same_placement(left, right):
    return (bool(left.refs) and left.refs == right.refs and bool(left.details.get("pod"))
            and left.details["pod"] == right.details.get("pod") and bool(left.details.get("nodes"))
            and left.details["nodes"] == right.details.get("nodes"))


def resolve_scope_disagreement(ledger, lead, alternate, predictions):
    def identity(candidate):
        return candidate["fault_object"], candidate["root_cause"]

    assessed = {identity(candidate): assess_selector_and_placement(ledger, candidate) for candidate in predictions}
    audit = [{"fault_object": key[0], "root_cause": key[1], "finding": asdict(value)} for key, value in assessed.items()]
    leading, rival = assessed[identity(lead)], assessed[identity(alternate)]
    mechanism = lead["root_cause"]
    readout = leading.details.get("placement_readout", {})
    if (lead["fault_object"] != alternate["fault_object"] or alternate["root_cause"] != SELECTOR
            or leading.status != "supported" or rival.status != "competing"
            or not same_placement(leading, rival) or rival.details.get("matching_nodes") != leading.details["nodes"]
            or rival.details.get("verified_single_blockers") != [mechanism]
            or readout.get("minimal_blocker_sets") != [[mechanism]]):
        return audit, None

    modeled = leading.details["blocked_nodes"]
    for key, finding in assessed.items():
        if key in (identity(lead), identity(alternate)):
            continue
        if (key[0] != lead["fault_object"] or key[1] not in modeled or modeled[key[1]]
                or finding.status not in ("competing", "unresolved") or not same_placement(leading, finding)):
            return audit, None

    return audit, asdict(leading)


class SymmetricPlacementReviewHooks(SelectorJointReviewHooks):
    def hold(self, state, step, event, decision, reason):
        if event.get("alternate_supported") and decision in ("continue", "abstain"):
            lead, alternate = event["lead_candidate"], event["reviewed_candidate"]
            audit, supported = resolve_scope_disagreement(self.ledger, lead, alternate, event["draft"]["top_3_predictions"])
            event["candidate_scope_audit"] = audit
            if supported:
                self.pending = None
                event.update(decision="accept", selected_check=None, scope_finding=supported, accepted_candidate=lead,
                             scope_resolution="lead_supported_and_selector_objection_undercut",
                             reason="The observed selector matches nodes, and exactly one modeled blocker covers that bound placement scope.")
                return step
        return super().hold(state, step, event, decision, reason)
