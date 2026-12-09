"""Resolve a bounded selector conflict from the already-cited snapshot."""

from dataclasses import asdict, replace
import json

from run_pilot import field
from runtime.core import OutputParser
from selector_joint_policy import SELECTOR, assess_selector_and_placement, selector_finding
from workload_binding import WorkloadBindingHooks


def certify_selector_conflict(ledger, lead, predictions, cited_steps):
    if lead["root_cause"] != SELECTOR:
        return None
    finding = selector_finding(ledger, lead)
    if (finding.status != "supported" or set(cited_steps) != set(finding.refs)
            or len({ledger.raw(ref) for ref, _ in ledger.facts("cluster")}) != 1):
        return None
    pod = finding.details["pod"]
    raw = ledger.raw(finding.refs[0])
    if ({ledger.raw(ref) for ref, observed in ledger.facts("pod") if observed["name"] == pod} != {raw}
            or field(raw, "Name") != pod or field(raw, "Namespace") != ledger.namespace
            or field(raw, "Node") != "<none>"):
        return None
    alternatives = [candidate for candidate in predictions
                    if (candidate["fault_object"], candidate["root_cause"]) != (lead["fault_object"], lead["root_cause"])]
    if any(assess_selector_and_placement(ledger, rival).status == "supported" for rival in alternatives):
        return None
    return finding


class ConflictEvidenceHooks(WorkloadBindingHooks):
    def hold(self, state, step, event, decision, reason):
        if decision in ("continue", "abstain") and event.get("verdict") == "conflict" and not event.get("valid_checks"):
            lead = event["lead_candidate"]
            source = event["draft"]
            refs = [row["step"] for row in event["evidence"]]
            certificate = certify_selector_conflict(self.ledger, lead, source["top_3_predictions"], refs)
            if certificate:
                details = certificate.details
                selector = ", ".join(f"{key}={value}" for key, value in sorted(details["selector"].items()))
                explanation = (f"Pending Pod {details['pod']} requires node labels {selector}. "
                               f"None of the {len(details['node_inventory'])} recorded nodes satisfies those labels.")
                final = source | {"key_evidence_summary": explanation}
                if OutputParser().validate_submit_payload(final) is None:
                    self.pending = None
                    event.update(decision="accept", selected_check=None, accepted_candidate=lead,
                                 scope_finding=asdict(certificate), reason=explanation,
                                 conflict_resolution="cited_observations_verify_selector_mismatch",
                                 incident_first_cause="unverified")
                    return replace(step, action_input=final, final_answer=json.dumps(final, ensure_ascii=False))
        return super().hold(state, step, event, decision, reason)
