"""Traceable single-question selection over a common, already validated action pool."""

from collections import deque
from dataclasses import dataclass
from contextlib import contextmanager
from contextvars import ContextVar

# Experiment-local switch only; ordinary runtime retains quality ranking.
_RANKING = ContextVar('cdea_ranking', default='quality')


def current_ranking():
    return _RANKING.get()


@contextmanager
def ranking_mode(mode):
    if mode not in {'quality','legacy'}:
        raise ValueError('Unknown CDEA ranking mode')
    token = _RANKING.set(mode)
    try:
        yield
    finally:
        _RANKING.reset(token)

# Bound nominal planning work per first action; exhaustion is not unreachability.
MAX_PLAN_STATES = 4096
DEFAULT_TOOL_LIMIT = 20


def remaining_tools(tools):
    """Prefer the executor's budget; use the frozen default for old interfaces."""
    remaining = getattr(tools, "remaining", None)
    if remaining is not None:
        return max(0, remaining)
    return max(0, DEFAULT_TOOL_LIMIT - tools.calls)


@dataclass(frozen=True)
class Action:
    signature: str
    outputs: frozenset
    prerequisites: frozenset = frozenset()


@dataclass(frozen=True)
class Branch:
    direction: str
    slots: frozenset
    consequence: str
    decision_test: bool = False
    condition_targets: frozenset = frozenset()
    competition_targets: frozenset = frozenset()


@dataclass(frozen=True)
class Question:
    text: str
    branches: tuple


def advice_decision(question, checks, remaining, strategy="cdea", *, contrast_ledger=None, candidate_state=None):
    """Plan current admitted read obligations, or preserve flat legacy advice."""
    signatures = tuple(dict.fromkeys(check.signature for check in checks))
    actions = [Action(signature, frozenset({signature})) for signature in signatures]
    groups = {group for check in checks for group in getattr(check, "read_groups", ())}
    if groups:
        # A filtered member of a joint batch is not a completed observation.
        decision_groups = {group for check in checks for group in getattr(check, "decision_groups", ())}
        condition_groups = {group for check in checks for group in getattr(check,"condition_groups",())}
        competition_groups = {group for check in checks for group in getattr(check,"competition_groups",())}
        branches = tuple(Branch(repr(sorted(batch)), goal, question, (batch, goal) in decision_groups,
                                frozenset(k for g, slots, k in condition_groups if g==batch and slots==goal),
                                frozenset(p for g, slots, p in competition_groups if g==batch and slots==goal))
                         for batch, goal in sorted(groups, key=lambda g: (sorted(g[0]), sorted(g[1]))))
    else:
        branches = tuple(Branch("supports", action.outputs, question) for action in actions)
    def contrast(feasible, original):
        from cdea_contrast import choose
        return choose(contrast_ledger, checks, feasible, original, remaining)

    def candidate_rank(eligible, original, quality, distances):
        from candidate_action_value import rank_in_planner
        return rank_in_planner(checks,candidate_state,remaining,eligible,original,quality,distances)

    decision = select(Question(question, branches), set(), actions, set(), remaining, strategy,
                      quality_first=bool(groups), contrast=contrast if contrast_ledger is not None else None,
                      candidate_rank=candidate_rank if candidate_state is not None else None)
    if groups:
        decision["read_goal_scope"] = "current_observed_validator_batch_not_verified_condition"
        decision["conditional_on_future_observation"] = True
    return decision


def expand(start, actions, *, backward=False):
    result = set(start)
    while True:
        if backward:
            new = result.union(*(a.prerequisites for a in actions if a.outputs & result))
        else:
            new = result.union(*(a.outputs for a in actions if a.prerequisites <= result))
        if result == new:
            return result
        result = new


def completion_distance(known, first, actions, branches, remaining):
    """Shortest nominal call count including first, or None with a limit flag.

    Slots grow monotonically in this abstraction. An action cannot add slots
    twice, so a visited slot set subsumes the history of useful actions.
    """
    initial = frozenset(known | first.outputs)
    goals = tuple(b.slots for b in branches)
    if any(goal <= initial for goal in goals):
        return 1, False
    queue = deque([(initial, 1)])
    seen = {initial}
    while queue:
        state, distance = queue.popleft()
        if distance >= remaining:
            continue
        for action in actions:
            if not action.prerequisites <= state or not action.outputs - state:
                continue
            successor = state | action.outputs
            if any(goal <= successor for goal in goals):
                return distance + 1, False
            if successor in seen or distance + 1 >= remaining:
                continue
            if len(seen) >= MAX_PLAN_STATES:
                return None, True
            seen.add(successor)
            queue.append((successor, distance + 1))
    return None, False


def choose(slots, branches, actions, attempted, remaining, policy):
    """Compatibility entry; both APIs use the same decision implementation."""
    question = Question("", tuple(Branch(d, frozenset(b), "") for d, b in branches))
    return select(question, slots, actions, attempted, remaining, policy)["selected"]


def select(question, known, actions, attempted, remaining, strategy, *, quality_first=False, contrast=None, candidate_rank=None):
    quality_first = quality_first and current_ranking()=="quality"
    if strategy not in ("cdea", "direct_fill"):
        raise ValueError("Unknown selection strategy")
    if len({a.signature for a in actions}) != len(actions):
        raise ValueError("Duplicate action signature")
    known = set(known)
    pending = sorted((a for a in actions if a.signature not in attempted), key=lambda a: a.signature)
    possible = expand(known, pending)
    branches = [b for b in question.branches if b.slots - known and b.slots <= possible]
    ready = [a for a in pending if a.prerequisites <= known and a.outputs - known]
    details = {
        "question": question.text, "strategy": strategy, "verified_slots": sorted(known), "remaining_calls": remaining,
        "branches": [{"direction": b.direction, "missing": sorted(b.slots - known),
                      "consequence": b.consequence, "nominally_reachable": b in branches}
                     for b in question.branches],
        "pool": [{"signature": a.signature, "nominal_outputs": sorted(a.outputs),
                  "missing_prerequisites": sorted(a.prerequisites - known),
                  "already_attempted": a.signature in attempted} for a in actions],
        "selected": None, "nominal_completion": [], "nominal_plans": [],
        "policy_comparison": {"scope": "same_nominal_action_pool_not_trajectory_effect",
                              "status": "no_feasible_action", "cdea": None, "direct_fill": None,
                              "feasible_actions": 0, "search_limited": False},
    }
    if remaining <= 0 or not branches or not ready:
        details["reason"] = "budget" if remaining <= 0 else "no_open_reachable_branch"
        return details
    missing = set().union(*(b.slots - known for b in branches))
    reachable_actions = [a for a in pending if a.prerequisites <= possible]
    closure = expand(missing, reachable_actions, backward=True) - known
    relevant = [a for a in reachable_actions if a.outputs & closure]
    distances = {}
    limited = False
    for action in ready:
        if not action.outputs & closure:
            continue
        distance, truncated = completion_distance(known, action, relevant, branches, remaining)
        details["nominal_plans"].append({"signature": action.signature, "calls": distance,
                                         "search_limited": truncated})
        limited |= truncated
        if distance is not None:
            distances[action.signature] = distance
    feasible = [a for a in ready if a.signature in distances]
    details["policy_comparison"]["search_limited"] = limited
    if not feasible:
        details["reason"] = ("nominal_planning_limit" if limited else
                             "no_branch_can_become_ready_with_last_call" if remaining == 1 else
                             "no_branch_within_remaining_budget")
        return details
    direct = lambda a: {b.direction for b in branches if b.slots <= known | a.outputs}
    distance_only = min(feasible, key=lambda a: (-len(direct(a)), distances[a.signature], a.signature))
    cdea_action = distance_only
    # Prefer an explicitly validator-designated local linkage test if its
    # full current read batch is reachable within budget. Not a probability
    # of success: the returned observations can still leave BML unknown.
    decisive = [b for b in branches if b.decision_test]
    decision_costs = {}
    if decisive:
        needed = set().union(*(b.slots-known for b in decisive))
        prerequisite_closure = expand(needed, relevant, backward=True)-known
        for action in feasible:
            if action.outputs & prerequisite_closure:
                d, truncated = completion_distance(known, action, relevant, decisive, remaining)
                limited |= truncated
                if d is not None:
                    decision_costs[action.signature] = d
        if decision_costs:
            cdea_action = min((a for a in feasible if a.signature in decision_costs),
                              key=lambda a: (decision_costs[a.signature], -len(direct(a)), a.signature))
        details["local_link_test_priority"] = {"scope": "nominal_read_batch_not_verified_linkage",
            "goal_count": len(decisive), "nominal_costs": decision_costs,
            "distance_only_selection": distance_only.signature,
            "priority_changed_selection": cdea_action.signature != distance_only.signature}
    if quality_first:
        from cdea_quality import rank_evidence_actions
        legacy_action = cdea_action
        quality = rank_evidence_actions(known, feasible, relevant, branches, remaining,
                                       expand=expand,completion_distance=completion_distance)
        if quality is not None:
            details["quality_priority"] = {"scope":"independently_reachable_declared_tests_not_verified_evidence",
                "status":quality["status"],"searches":quality["searches"],
                "legacy_selection":legacy_action.signature}
            if quality["status"]=="evaluated":
                ranks=quality["ranks"]
                # Quality lexicographic first. Preserve legacy behavior only
                # for ties (or incomplete bounded search).
                best=max(ranks.values())
                winners=[a for a in feasible if ranks[a.signature]==best]
                cdea_action=(legacy_action if legacy_action in winners else
                    min(winners,key=lambda a:(distances[a.signature],a.signature)))
                details["quality_priority"].update(
                    scores={key:list(rank) for key,rank in ranks.items()},
                    selected_score=list(ranks[cdea_action.signature]),
                    legacy_score=list(ranks[legacy_action.signature]),
                    changed_selection=cdea_action.signature!=legacy_action.signature)
            else:
                limited=True
    if quality_first and any(b.competition_targets for b in branches):
        from cdea_quality import joint_profiles
        previous=cdea_action
        joint=joint_profiles(known,feasible,relevant,branches,remaining,expand=expand)
        details["joint_priority"]={"scope":"single_nominal_sequence_attributable_tests_not_verified_evidence",
            "status":joint["status"],"states":joint["states"]}
        if joint["status"]=="evaluated":
            ranks=joint["ranks"]
            best=max(ranks.values())
            winners=[a for a in feasible if ranks[a.signature]==best]
            cdea_action=previous if previous in winners else min(winners,key=lambda a:(distances[a.signature],a.signature))
            details["joint_priority"].update(scores={k:list(v) for k,v in ranks.items()},
                selected_score=list(ranks[cdea_action.signature]),
                changed_selection=cdea_action.signature!=previous.signature)
        else:
            limited=True
    # Optional native CDEA tie-break on the SAME reachable pool. Do not
    # override typed mechanism, linkage, joint or incomplete-search decisions.
    if quality_first and strategy == "cdea" and contrast and not limited:
        scores = details.get("quality_priority", {}).get("scores", {})
        eligible = {a.signature for a in feasible
                    if scores.get(a.signature) == scores.get(cdea_action.signature)}
        pref = contrast(eligible, cdea_action.signature)
        if pref and pref["selected"] in eligible:
            details["contrast_priority"] = pref
            cdea_action = next(a for a in feasible if a.signature == pref["selected"])
    # Candidate-aware ranking stays INSIDE the planner. Preserve explicit
    # joint/certificate/linkage obligations and do not override a scoped
    # contrast that already chose a different admitted source.
    if (quality_first and strategy=="cdea" and candidate_rank and not limited
            and not details.get("contrast_priority",{}).get("changed")):
        scores=details.get("quality_priority",{}).get("scores",{})
        joint_scores=details.get("joint_priority",{}).get("scores",{})
        old=cdea_action.signature
        if old in scores:
            eligible={a.signature for a in feasible if a.signature in scores
                      and scores[a.signature][0]==scores[old][0]
                      and (not joint_scores or joint_scores.get(a.signature)==joint_scores.get(old))
                      and (old not in decision_costs or decision_costs.get(a.signature)==decision_costs[old])}
            pref=candidate_rank(eligible,old,scores,distances)
            if pref["selected"] not in eligible:
                raise ValueError("Candidate rank selected outside protected feasible pool")
            details["candidate_value_priority"]=pref
            cdea_action=next(a for a in feasible if a.signature==pref["selected"])
            # Score and selection audit must describe the same action.
            details["quality_priority"]["selected_score"]=scores[cdea_action.signature]
            details["quality_priority"]["changed_selection"]=(
                cdea_action.signature!=details["quality_priority"]["legacy_selection"])
            if joint_scores:
                details["joint_priority"]["selected_score"]=joint_scores[cdea_action.signature]
    dependencies = closure - missing
    targets = [a for a in feasible if a.outputs & missing]
    used = missing
    if not targets:
        targets = [a for a in feasible if a.outputs & dependencies]
        used = dependencies
    fill_action = max(targets, key=lambda a: len(a.outputs & used))
    details["policy_comparison"] = {
        "scope": "same_nominal_action_pool_not_trajectory_effect",
        "status": "same" if cdea_action.signature == fill_action.signature else "different",
        "cdea": cdea_action.signature, "direct_fill": fill_action.signature,
        "feasible_actions": len(feasible), "search_limited": limited,
        "cdea_nominal_calls": distances[cdea_action.signature],
        "direct_fill_nominal_calls": distances[fill_action.signature],
    }
    if strategy == "cdea":
        action = cdea_action
        details["reason"] = (("prefer_typed_nway_discriminator" if "selected_nway_tests" in details["candidate_value_priority"]
                              else "prefer_bound_candidate_comparison_test") if details.get("candidate_value_priority",{}).get("changed")
                             else "prefer_scoped_comparison_input" if details.get("contrast_priority", {}).get("changed")
                             else "prioritize_joint_competition_obligations" if details.get("joint_priority",{}).get("status")=="evaluated"
                             else "prioritize_declared_evidence_tests" if details.get("quality_priority",{}).get("status")=="evaluated"
                             else "prioritize_feasible_local_link_test" if decision_costs else
                             "prioritize_branch_readiness_or_shortest_nominal_plan")
    else:
        action = fill_action
        details["reason"] = "fill_most_direct_slots_or_their_dependencies"
    details.update(selected=action.signature, nominal_completion=sorted(direct(action)),
                   novel_nominal_slots=sorted(action.outputs - known),
                   nominal_calls_to_branch=distances[action.signature])
    return details
