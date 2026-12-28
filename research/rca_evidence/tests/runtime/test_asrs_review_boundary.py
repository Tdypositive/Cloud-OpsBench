"""No-provider checks at the native ASRS submit boundary."""
from copy import deepcopy
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from asrs import snapshot_hooks
from asrs_review_boundary import review_ticket, revision_epoch
from test_asrs_code_defect import add
import test_asrs_bounded as bounded_fixture
from asrs_workload import PROTOCOL, SELECTOR


def make_draft(cause, note="first"):
    other = SELECTOR if cause == PROTOCOL else PROTOCOL
    return {"key_evidence_summary": note, "top_3_predictions": [
        {"rank": i, "root_cause": choice, "fault_object": "app/app"}
        for i, choice in enumerate((cause, other), 1)]}


def make_packet(_ledger, draft):
    candidates = {f"C{i}": dict(row, id=f"C{i}")
                  for i, row in enumerate(draft["top_3_predictions"], 1)}
    observations = [{"ref": e["step"], "raw": step.observation}
                    for e, step in zip(_ledger.entries, _ledger.steps)]
    return NS(lead="C1", candidates=candidates, observations=observations)


class NativeBoundary(unittest.TestCase):
    def setUp(self):
        self.ledger = bounded_fixture.BoundedTest().fixture(proto="UDP").ledger
        self.state = NS(case_id="same-capture", question="Service request fails",
                        metadata={"query": "Service request fails"}, stop_reason=None)
        self.calls = []
        self.responses = []
        engine = NS(component=NS(load_rules=lambda: {}, ComponentASRS=object))

        def hold(state, step, event, status, reason):
            event.update(decision=status, reason=reason)
            return NS(action_type="internal", draft=deepcopy(step.action_input))

        modules = {"harness.hooks": NS(HarnessHooks=object),
                   "numbered_integration": NS(NumberedReviewHooks=object),
                   "claim_integration": NS(ClaimHooks=NS(hold=hold)),
                   "numbered_review": NS(ReviewPacket=NS(from_draft=make_packet)),
                   "shared_gap_loop": NS(append_observation=None),
                   "diagnostic_progress": NS(bind_recovery_hook=lambda cls: cls)}
        with patch.dict(sys.modules, modules):
            factory = snapshot_hooks(engine, observable=True, semantic_assisted=True,
                native_isolation=True, automatic_acquisition=False, best_effort=True,
                adaptive_review=True, joint_review=True, bounded_code_review=True,
                selective_review=True)
            self.hook = factory(self.ledger, NS(), NS(remaining=10), {}, "", review_model=None,
                settings=NS(goal="snapshot", acquisition="native", review_tokens=2048))

        def review(state, packet, event):
            self.calls.append(event.get("bounded_numbered_review"))
            verdict, error, mutate = self.responses.pop(0)
            event["review_attempts"].append({"error": error, "model_call": len(self.calls)})
            if error == "request_failed":
                state.stop_reason = "run_failure"
            if mutate == "draft":
                event["draft"]["key_evidence_summary"] = "mutated while under review"
            elif mutate == "receipt":
                self.ledger.steps[-1].observation += " Changed after review was dispatched."
            if verdict is None:
                return None, ""
            return {"verdict": verdict, "candidate_id": "C2" if verdict == "other" else "C1",
                    "evidence": [] if verdict == "unknown" else [{"id": "E4.0"}]} | (
                        {"verdict": "supported"} if verdict == "other" else {}), ""
        self.hook.request_review = review

    def submit(self, cause=PROTOCOL, *, note="first"):
        draft = make_draft(cause, note)
        step = NS(step_id=10+len(self.hook.events), action_type="submit", error=None, action_input=draft)
        outcome = self.hook.after_action(self.state, step)
        event = self.hook.events[-1]
        self.assertNotIn("asrs_error", event)
        return outcome, event

    def test_scope_bounded_acceptance_requires_a_valid_agreement(self):
        self.responses.append(("supported", None, None))
        outcome, event = self.submit()
        gate = event["asrs_decision"]
        self.assertEqual(outcome.action_type, "submit")
        self.assertEqual(self.calls, [True])
        self.assertEqual(gate["terminal_status"], "resolved_bounded_local")
        self.assertEqual(gate["conditions"][PROTOCOL+"@app/app"]["X"], "unknown")
        self.assertEqual(event["numbered_review_boundary"]["outcome"], "agrees")
        self.assertFalse(event["numbered_review_boundary"]["independent_evidence_added"])

    def test_nonagreement_retains_the_draft_and_does_not_reschedule_for_prose(self):
        for verdict, classification in (("conflict", "disagrees"), ("unknown", "unresolved"),
                                         ("other", "different_candidate")):
            with self.subTest(verdict=verdict):
                self.setUp()
                self.responses.append((verdict, None, None))
                outcome, event = self.submit()
                self.assertEqual(outcome.action_type, "internal")
                self.assertEqual(event["decision"], "abstain")
                self.assertEqual(event["numbered_review_boundary"]["outcome"], classification)
                outcome, event = self.submit(note="reworded, identical ranked hypotheses")
                self.assertEqual(outcome.action_type, "internal")
                self.assertEqual(self.calls, [True])
                self.assertEqual(event["numbered_review_boundary"]["outcome"], "already_assessed")

    def test_invalid_and_truncated_are_not_transport_or_causal_disagreement(self):
        for error, classification, final in (("invalid_json", "invalid", "format_incomplete"),
            ("incomplete_model_output", "incomplete", "format_incomplete"),
            ("request_failed", "transport_failure", "run_failure")):
            with self.subTest(error=error):
                self.setUp()
                self.responses.append((None, error, None))
                outcome, event = self.submit()
                self.assertEqual(outcome.action_type, "internal")
                self.assertEqual(event["decision"], final)
                self.assertEqual(event["numbered_review_boundary"]["outcome"], classification)
                self.assertNotIn("verdict", event)
                self.assertNotIn("evidence", event)
                self.assertEqual(self.calls, [True])

    def test_in_place_changes_invalidate_a_positive_review(self):
        for mutation in ("draft", "receipt"):
            with self.subTest(mutation=mutation):
                self.setUp()
                self.responses.append(("supported", None, mutation))
                outcome, event = self.submit()
                self.assertEqual(outcome.action_type, "internal")
                self.assertEqual(event["decision"], "abstain")
                self.assertEqual(event["numbered_review_boundary"]["outcome"], "stale")
                self.assertNotIn("evidence", event)

    def test_alternative_requires_a_fresh_model_draft_then_revalidates(self):
        outcome, event = self.submit(SELECTOR)
        self.assertEqual(outcome.action_type, "internal")
        self.assertEqual(event["review_phase"], "deferred_qualified_alternative")
        self.assertEqual(event["decision"], "continue")
        self.assertEqual(self.hook.pending["qualified_candidate"]["root_cause"], PROTOCOL)
        self.assertFalse(self.calls)
        self.responses.append(("supported", None, None))
        outcome, event = self.submit(PROTOCOL)
        self.assertEqual(outcome.action_type, "submit")
        self.assertEqual(event["numbered_review_boundary"]["outcome"], "agrees")

    def test_exact_binding_and_observed_epoch_have_different_jobs(self):
        draft = make_draft(PROTOCOL)
        packet = make_packet(self.ledger, draft)
        refs = {self.ledger.entries[-1]["step"]}
        alt = {"root_cause": PROTOCOL, "fault_object": "app/app", "comparison_refs": sorted(refs)}
        first = review_ticket(self.ledger, self.state, draft, packet, {}, "consistency", refs)
        epoch = revision_epoch(self.ledger, self.state, alt)
        # Inserting a duplicate or failure does not establish a new basis.
        entry, step = deepcopy(self.ledger.entries[-1]), deepcopy(self.ledger.steps[-1])
        entry["step"] = step.step_id = 99
        self.ledger.entries.append(entry)
        self.ledger.steps.append(step)
        latest_refs = {99}
        latest_alt = dict(alt, comparison_refs=sorted(latest_refs))
        self.assertEqual(revision_epoch(self.ledger, self.state, latest_alt), epoch)
        second = review_ticket(self.ledger, self.state, draft, packet, {}, "consistency", latest_refs)
        self.assertEqual(first[0], second[0])
        self.assertNotEqual(first[1], second[1])
        entry["status"] = "error"
        self.assertEqual(revision_epoch(self.ledger, self.state, alt), epoch)
        entry["status"] = "observed"
        step.observation += " genuinely changed"
        self.assertNotEqual(revision_epoch(self.ledger, self.state, latest_alt), epoch)

    def test_unrelated_successful_log_does_not_rearm_proof_or_review(self):
        self.responses.append(("unknown", None, None))
        _, first = self.submit()
        frozen = first["numbered_review_boundary"]["packet_fingerprint"]
        add(self.ledger, "GetErrorLogs", {"service_name": "unrelated",
            "namespace": self.ledger.namespace}, "A distinct successful unrelated log.")
        self.assertEqual(self.ledger.entries[-1]["status"], "observed")
        _, second = self.submit()
        self.assertEqual(self.calls, [True])
        boundary = second["numbered_review_boundary"]
        self.assertEqual(boundary["outcome"], "already_assessed")
        self.assertNotEqual(boundary["packet_fingerprint"], frozen)

    def test_changed_comparable_receipt_rearms_the_review(self):
        self.responses.extend([("unknown", None, None), ("supported", None, None)])
        _, event = self.submit()
        self.assertEqual(event["numbered_review_boundary"]["outcome"], "unresolved")
        # A change in current observed protocol proof (still a discrepancy)
        # must permit a fresh terminal comparison on the new snapshot.
        entry, step = self.ledger.entries[-1], self.ledger.steps[-1]
        old = step.observation
        self.assertIn("UDP", old)
        from hashlib import sha256
        step.observation = old.replace("UDP", "SCTP")
        entry["observation_sha256"] = sha256(step.observation.encode()).hexdigest()
        outcome, event = self.submit()
        self.assertEqual(self.calls, [True, True])
        self.assertEqual(outcome.action_type, "submit")
        self.assertEqual(event["numbered_review_boundary"]["outcome"], "agrees")

    def test_unrelated_successful_log_does_not_rearm_redraft(self):
        _, first = self.submit(SELECTOR)
        self.assertEqual(first["review_phase"], "deferred_qualified_alternative")
        add(self.ledger, "GetErrorLogs", {"service_name": "unrelated",
            "namespace": self.ledger.namespace}, "An unrelated independently fetched log.")
        _, second = self.submit(SELECTOR)
        self.assertNotEqual(second["review_phase"], "deferred_qualified_alternative")
        self.assertFalse(self.calls)

    def test_stale_before_dispatch_holds_without_asking_the_reviewer(self):
        from asrs_bounded import graded_decide
        # Start with a matching receipt; vary it after the original draft
        # has been bound but before a numbered review can be sent.
        def before_dispatch(*args, **kwargs):
            gate = graded_decide(*args, **kwargs)
            self.ledger.steps[-1].observation += " amended between draft and assessment"
            return gate
        with patch("asrs_bounded.graded_decide", side_effect=before_dispatch):
            outcome, event = self.submit()
        self.assertEqual(self.calls, [])
        self.assertEqual(outcome.action_type, "internal")
        self.assertEqual(event["numbered_review_boundary"]["outcome"], "stale_at_entry")
        self.assertNotIn("evidence", event)


if __name__ == "__main__":
    unittest.main()
