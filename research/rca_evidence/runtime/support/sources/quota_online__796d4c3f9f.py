"""Publish verified quota evidence irrespective of how the controller was read."""

from dataclasses import asdict
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
VERIFIER = HERE.parent / "Pod数量配额核验预实验"
sys.path.insert(0, str(VERIFIER))

from runtime_kernel import previous
from quota_by_dimension import DimensionASRS, VERIFIERS, quota_by_dimension


class ObservedQuotaASRS(DimensionASRS):
    def __init__(self, *args, settings, review_model, controller_route):
        super().__init__(*args, settings=settings, review_model=review_model, controller_route=controller_route)
        self.quota_notices = []

    def after_action(self, state, step):
        old = self.controller_evidence
        result = super().after_action(state, step)
        if step.action_type == result.action_type == "tool" and not result.error:
            candidates = []
            for kind in VERIFIERS:
                candidate = {"fault_object": f"namespace/{self.ledger.namespace}", "root_cause": kind}
                proof = quota_by_dimension(self.ledger, candidate)
                if proof.status == "supported":
                    candidates.append({"candidate": candidate, "finding": asdict(proof)})
            self.controller_evidence = candidates[0] if len(candidates) == 1 else None
            if self.controller_evidence and old != self.controller_evidence:
                proof = self.controller_evidence["finding"]
                self.quota_notices.append({"step": step.step_id, "candidate": self.controller_evidence["candidate"],
                                           "source_steps": proof["refs"], "scope": proof["scope"]})
        return result


QuotaContext = previous.policy.ControllerContext
