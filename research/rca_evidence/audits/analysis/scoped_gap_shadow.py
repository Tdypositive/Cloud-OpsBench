"""Shadow-only, deterministic status for one scoped evidence gap.

Use only adapter-verified facts. This module does not validate raw tool
outputs, acquire evidence, pick actions, rank candidates, or stop an agent.
A state change here is not a finding that any candidate is correct.
"""
from dataclasses import dataclass
from enum import Enum
import re


class Phase(str, Enum):
    TESTABLE = "testable"
    BLOCKED = "blocked"
    NO_VALIDATED_CAPABILITY = "quiescent_no_validated_capability"
    NO_CURRENT_OFFER = "quiescent_no_current_offer"
    CAPABILITY_VIEW_INCOMPLETE = "capability_inventory_unverified"


class Evidence(str, Enum):
    UNKNOWN = "unknown"
    INDEPENDENT_INPUT = "independent_scoped_input"
    CONFLICT = "conflict"


class Signal(str, Enum):
    DIRECT = "independently_validated_discriminator"
    CONFLICT = "independently_validated_conflict"
    CONTEXT = "context_only"


class Blocker(str, Enum):
    DEPENDENCY = "required_dependency_not_ready"
    ACCESS = "execution_access_withheld"
    CONFLICT = "unresolved_receipt_conflict"


@dataclass(frozen=True)
class Gap:
    # Same order as native_progress.QUESTION_FIELDS:
    # goal, window, entry, target, dimension.
    question: tuple
    predicate: str

    def __post_init__(self):
        if (type(self.question) is not tuple or len(self.question) != 5
                or not _name(self.question[0]) or not _name(self.predicate)
                or any(x is not None and not _name(x) for x in self.question)):
            raise ValueError("expected one canonical question and a concrete missing predicate")


@dataclass(frozen=True)
class Capability:
    gap: Gap
    # Canonical signature of the independently validated, scoped
    # capability contract, not its name or an unrelated registry version.
    contract: str
    registered: bool
    verified: bool


@dataclass(frozen=True)
class Check:
    gap: Gap
    contract: str
    basis: tuple
    # Each pair is (typed outcome ID, comparison consequence ID) from the
    # independent admission adapter, not model text or guessed outcomes.
    outcomes: tuple
    verified_scope_and_discrimination: bool
    blocker: Blocker | None = None


@dataclass(frozen=True)
class Receipt:
    gap: Gap
    ref: int
    # Complete typed witness basis. The adapter still validates each
    # receipt's role and scope; the reducer checks same-frame visibility.
    basis: tuple
    status: str
    # Normalized comparison significance; it excludes receipt ID, tool
    # retry ID and raw formatting. A matching signature is not progress.
    meaning: str
    signal: Signal
    verified: bool


@dataclass(frozen=True)
class Frame:
    # Immutable diagnosis / arm / ledger identity, supplied by the adapter.
    # Question tuples and signed receipt IDs can repeat in other diagnoses.
    ledger_identity: str
    gap: Gap
    # Already verified visible receipts for this model request, not a list
    # taken from the model's citation text. Recompute at the audit boundary.
    visible: frozenset
    stalled: bool
    # Complete enumeration of *validator-known* capabilities for this
    # gap, never a claim to enumerate every native channel in the world.
    capability_inventory_complete: bool
    capabilities: tuple = ()
    checks: tuple = ()
    receipts: tuple = ()


@dataclass(frozen=True)
class State:
    ledger_identity: str
    gap: Gap
    revision: int = 0
    known_contracts: frozenset = frozenset()
    active_contracts: frozenset = frozenset()
    seen_receipts: frozenset = frozenset()
    issued: frozenset = frozenset()
    conflict_notices: frozenset = frozenset()
    evidence: Evidence = Evidence.UNKNOWN


@dataclass(frozen=True)
class View:
    state: State
    phase: Phase
    blocked_reasons: tuple
    novel_refs: tuple
    advisory: str | None
    stalled: bool
    # An explicit non-authority marker for logs/serialization. A testable
    # scope is not an instruction to act or an acceptance decision.
    advisory_only: bool = True


def _name(value):
    return type(value) is str and bool(value.strip()) and value == value.strip()


def _hash(value):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _ref(value):
    return type(value) is int and value != 0


def _outcomes(choices):
    if type(choices) is not tuple or len(choices) < 2:
        return False
    if not all(type(pair) is tuple and len(pair) == 2 and all(_name(v) for v in pair)
               for pair in choices):
        return False
    return (len({p[0] for p in choices}) == len(choices)
            and len({p[1] for p in choices}) >= 2)


def reduce_gap(previous, frame):
    """Advance exactly one existing scope; no side effects or action selection.

    Passing a frame for another scope or ledger cannot reset this state.
    Complete validated snapshots or explicit verified withdrawal can clear
    an active contract; silence in an incomplete current view cannot.
    Only current attestation can support an offer. Conflict remains explicit
    until a future adapter can prove resolution.
    """
    if (not isinstance(frame, Frame) or not isinstance(frame.gap, Gap) or not _hash(frame.ledger_identity)
            or type(frame.stalled) is not bool or type(frame.visible) is not frozenset
            or type(frame.capability_inventory_complete) is not bool
            or not all(_ref(r) for r in frame.visible)
            or any(type(values) is not tuple for values in (frame.capabilities, frame.checks, frame.receipts))):
        raise ValueError("invalid scoped frame")
    if previous is not None and (not isinstance(previous, State) or previous.gap != frame.gap
                                 or previous.ledger_identity != frame.ledger_identity):
        raise ValueError("cannot update a different diagnostic gap or ledger")
    old = previous if previous is not None else State(frame.ledger_identity, frame.gap)
    attestations = {}
    for c in frame.capabilities:
        if (not isinstance(c, Capability) or c.gap != frame.gap or c.verified is not True
                or not _hash(c.contract) or type(c.registered) is not bool):
            continue
        if c.contract in attestations and attestations[c.contract] != c.registered:
            raise ValueError("conflicting current capability attestations")
        attestations[c.contract] = c.registered
    current_contracts = frozenset(contract for contract, registered in attestations.items() if registered)
    withdrawn = frozenset(attestations) - current_contracts
    known_contracts = old.known_contracts | current_contracts
    active_contracts = (current_contracts if frame.capability_inventory_complete
                        else (old.active_contracts | current_contracts) - withdrawn)
    eligible = [c for c in frame.checks if isinstance(c, Check) and c.gap == frame.gap
                and _hash(c.contract) and c.contract in current_contracts
                and c.verified_scope_and_discrimination is True
                and type(c.basis) is tuple and c.basis and all(_ref(r) for r in c.basis)
                and set(c.basis) <= frame.visible and _outcomes(c.outcomes)
                and (c.blocker is None or isinstance(c.blocker, Blocker))]
    if any(c.blocker is None for c in eligible):
        phase = Phase.TESTABLE
    elif eligible:
        phase = Phase.BLOCKED
    elif current_contracts:
        phase = Phase.NO_CURRENT_OFFER
    elif frame.capability_inventory_complete:
        phase = Phase.NO_VALIDATED_CAPABILITY
    else:
        phase = Phase.CAPABILITY_VIEW_INCOMPLETE

    incoming = {}
    old_by_ref = {ref: (signal, meaning) for ref, signal, meaning in old.seen_receipts}
    for r in frame.receipts:
        if (not isinstance(r, Receipt) or r.gap != frame.gap or r.status != "observed"
                or r.verified is not True or not _ref(r.ref)
                or type(r.basis) is not tuple or not all(_ref(v) for v in r.basis)
                or r.ref not in r.basis or not set(r.basis) <= frame.visible
                or not isinstance(r.signal, Signal) or r.signal == Signal.CONTEXT or not _hash(r.meaning)):
            continue
        current = (r.signal, r.meaning)
        if ((r.ref in old_by_ref and old_by_ref[r.ref] != current)
                or (r.ref in incoming and incoming[r.ref] != current)):
            raise ValueError("contradictory identity for one observation reference")
        incoming[r.ref] = current
    seen = set(old.seen_receipts)
    meanings = {(signal, meaning) for _, signal, meaning in seen}
    novel = []
    evidence = old.evidence
    for ref, (signal, meaning) in sorted(incoming.items()):
        seen.add((ref, signal, meaning))
        if (signal, meaning) in meanings:
            continue
        meanings.add((signal, meaning))
        novel.append(ref)
        if signal == Signal.CONFLICT:
            evidence = Evidence.CONFLICT
        elif evidence == Evidence.UNKNOWN:
            evidence = Evidence.INDEPENDENT_INPUT

    changed = bool(novel or active_contracts != old.active_contracts)
    issued = frozenset() if changed else old.issued
    conflict_notices = old.conflict_notices
    advisory = None
    if frame.stalled and evidence == Evidence.CONFLICT:
        conflicts = frozenset(meaning for signal, meaning in meanings if signal == Signal.CONFLICT)
        if conflicts - conflict_notices:
            advisory = "review_conflicting_scoped_receipts"
            conflict_notices |= conflicts
    elif frame.stalled:
        if evidence == Evidence.INDEPENDENT_INPUT:
            advisory = "review_verified_scoped_input_without_promoting"
        elif phase == Phase.BLOCKED:
            advisory = "record_temporary_blocker_without_claiming_absence"
        elif phase == Phase.NO_VALIDATED_CAPABILITY:
            advisory = "preserve_unknown_no_validated_capability"
        elif phase == Phase.NO_CURRENT_OFFER:
            advisory = "preserve_unknown_no_current_admitted_offer"
        elif phase == Phase.CAPABILITY_VIEW_INCOMPLETE:
            advisory = "preserve_unknown_capability_inventory_unverified"
        if advisory is not None and advisory in issued:
            advisory = None
        if advisory is not None:
            issued = issued | {advisory}
    state = State(frame.ledger_identity, frame.gap, old.revision + int(changed),
                  known_contracts, active_contracts, frozenset(seen), issued, conflict_notices, evidence)
    return View(state, phase, tuple(sorted({c.blocker.value for c in eligible if c.blocker is not None})),
                tuple(novel), advisory, frame.stalled)
