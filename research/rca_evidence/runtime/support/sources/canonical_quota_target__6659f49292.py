"""Canonicalize the exact ledger namespace when the claim type already identifies its scope."""

from dataclasses import replace
import json

import run_independent_quota as pilot


class CanonicalQuotaASRS(pilot.revised.DirectionalQuotaASRS):
    def after_action(self, state, step):
        if step.action_type != "submit" or step.error or self.settings.goal != pilot.r.INCIDENT_GOAL:
            return super().after_action(state, step)
        bare_namespace = self.ledger.namespace
        typed = f"namespace/{bare_namespace}"
        supported_claims = {pilot.quota.FAULT, pilot.policy.NO_ATTRIBUTION, pilot.policy.UNKNOWN}
        changes, predictions = [], []
        for candidate in step.action_input["top_3_predictions"]:
            if candidate["fault_object"] == bare_namespace and candidate["root_cause"] in supported_claims:
                changes.append({"rank": candidate["rank"], "input": bare_namespace, "bound": typed})
                candidate = candidate | {"fault_object": typed}
            predictions.append(candidate)
        if not changes:
            return super().after_action(state, step)
        payload = step.action_input | {"top_3_predictions": predictions}
        result = super().after_action(state, replace(step, action_input=payload, final_answer=json.dumps(payload)))
        self.events[-1]["canonicalized_fault_objects"] = changes
        return result
