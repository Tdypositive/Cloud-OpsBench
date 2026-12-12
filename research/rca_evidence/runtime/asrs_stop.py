"""Deterministic graded snapshot stop controller.

The independent evidence gate supplies qualification; the controller chooses
an executable transition. Qualification alone is never native acceptance.
Budget costs are lower bounds, not guarantees of completing future paths.
"""
from dataclasses import dataclass
from enum import Enum


class Action(str, Enum):
    READ = "read"
    REPAIR = "repair"
    REDRAFT = "redraft"
    REVIEW = "review"
    ACCEPT = "accept"
    ABSTAIN = "abstain"
    PROVISIONAL = "provisional"


@dataclass(frozen=True)
class Transition:
    action: Action
    reason: str
    tools: int = 0
    models: int = 0

    def report(self):
        return {"action":self.action.value,"reason":self.reason,
                "minimum_tools":self.tools,"minimum_models":self.models}


def choose(gate, *, remaining_tools, remaining_models, draft_fresh,
           alternative=None, repair_used=False, review_state="pending",
           read_available=False, adaptive_review=False):
    """Choose one action; do not mutate a draft or execute tools.

    review_state is pending, matched, rejected, invalid or changed.
    Only the runtime can establish a matched validated review of the
    exact current draft and unchanged evidence.
    """
    if type(adaptive_review) is not bool:
        raise ValueError("Expected boolean adaptive review option")
    if min(remaining_tools,remaining_models)<0:
        raise ValueError("negative remaining budget")
    if review_state not in {"pending","matched","rejected","invalid","changed"}:
        raise ValueError("unknown review state")
    decision=gate.get("decision")
    terminal=gate.get("terminal_status")
    if decision not in {"accept","continue","abstain"}:
        raise ValueError("unknown gate decision")
    if review_state in {"invalid","changed"}:
        return Transition(Action.ABSTAIN,"numbered_review_unvalidated" if review_state=="invalid" else "review_evidence_changed")
    if decision=="continue":
        if read_available and remaining_tools>=1 and remaining_models>=2:
            return Transition(Action.READ,"admitted_evidence_action",1,2)
        return Transition(Action.ABSTAIN,"read_budget_or_action_unavailable")
    if decision=="abstain" and terminal=="stalled" and alternative and not repair_used and remaining_models>=2:
        return Transition(Action.REPAIR,"qualified_alternative_requires_fresh_draft",0,2)
    qualified=decision=="accept" or terminal=="provisionally_resolved"
    if not qualified:
        return Transition(Action.ABSTAIN,gate.get("reason") or "independent_gate_stalled")
    if not draft_fresh:
        if remaining_models>=2:
            return Transition(Action.REDRAFT,"fresh_review_required",0,2)
        return Transition(Action.ABSTAIN,"review_budget_exhausted")
    if review_state=="pending":
        if adaptive_review and not read_available:
            from asrs_adaptive_review import review_requirement
            if review_requirement(gate,draft_fresh=draft_fresh)=="program_verified_no_review":
                return Transition(Action.ACCEPT,"program_verified_no_review")
        # A provisional result still counts as abstention. Do not spend
        # an extra model call on an already rejected, fresh draft just
        # to populate supplementary telemetry. No accepted path is waived.
        if decision=="abstain" and terminal=="provisionally_resolved" and gate.get("acceptance_policy")=="observable_sufficient":
            return Transition(Action.PROVISIONAL,"unreviewed_provisional_not_native_accept")
        if remaining_models>=1:
            return Transition(Action.REVIEW,"qualified_stable_evidence",0,1)
        return Transition(Action.ABSTAIN,"review_budget_exhausted")
    if review_state=="matched":
        if decision=="accept":
            return Transition(Action.ACCEPT,gate["reason"])
        return Transition(Action.PROVISIONAL,"local_attribution_residual_uncertainty")
    return Transition(Action.ABSTAIN,"review_guard" if decision=="accept" else "provisional_review_guard")
