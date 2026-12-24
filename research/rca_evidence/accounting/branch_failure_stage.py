"""Bounded, in-memory release failure location. Never an admission or retry rule."""
from contextlib import contextmanager
from contextvars import ContextVar
from enum import Enum
import json
import sys

class Stage(Enum):
    UNKNOWN="unknown"
    RELEASE_SETUP="release_execution_setup"
    SDK_ENTER="sdk_context_enter"
    SDK_EXIT="sdk_context_exit"
    GUARD_SETUP="guard_setup"
    REQUEST_ADMISSION="request_admission"
    CLAIM_PREPARE="claim_prepare"
    CLAIM_COMMIT="claim_cas"
    CLAIM_ACK="claim_ack_readback"
    RESERVE_PREPARE="reserve_prepare"
    RESERVE_COMMIT="reserve_cas"
    RESERVE_ACK="reserve_ack_readback"
    RESERVE_CLEAN_CAP_CHECK="reserve_clean_cap_verification"
    PROVIDER_SDK="provider_sdk_call_boundary"
    PROVIDER_USAGE="provider_usage_validation"
    PROVIDER_RECEIPT_FIELDS="provider_model_id_or_usage_validation"
    RECEIPT_BOUNDS="receipt_identity_and_debit_validation"
    RETAIN="local_receipt_retention"
    SETTLE_PREPARE="settle_prepare"
    SETTLE_COMMIT="settle_cas"
    SETTLE_ACK="settle_ack_readback"
    RECOVERY_HEAD="settlement_reconciliation_head"
    RECOVERY_VALIDATE="settlement_reconciliation_verify"
    RECOVERY_PREPARE="settlement_reconciliation_prepare"
    RECOVERY_COMMIT="settlement_reconciliation_cas"
    RECOVERY_ACK="settlement_reconciliation_ack_readback"
    RECONCILED_CLOSE="settlement_reconciled_batch_closed"
    FIXED_REPLY="fixed_reply_retention"
    WORKER_START="native_worker_start"
    WORKER_PROTOCOL="native_worker_ipc_protocol"
    WORKER_DELIVERY="native_worker_reply_delivery"
    WORKER_COMPLETION="native_worker_completion"
    WORKER_CLEANUP="native_worker_cleanup"
    WORKER_CENSOR="native_worker_clean_cap_confirmation"
    POST_WORKER="post_worker_summary"

_state=ContextVar("branch_failure_stage",default=None)

class _State:
    def __init__(self):
        self.active=True
        self.current=Stage.UNKNOWN
        self.first=None
        self.reconciling=False
        self.recovery_from=None
        self.first_recovery_from=None

_TRANSITIONS={
    "claim":(Stage.CLAIM_PREPARE,Stage.CLAIM_COMMIT,Stage.CLAIM_ACK),
    "reserve":(Stage.RESERVE_PREPARE,Stage.RESERVE_COMMIT,Stage.RESERVE_ACK),
    "settle":(Stage.SETTLE_PREPARE,Stage.SETTLE_COMMIT,Stage.SETTLE_ACK)
}
_RECOVERY=(Stage.RECOVERY_PREPARE,Stage.RECOVERY_COMMIT,Stage.RECOVERY_ACK)
_SETTLEMENT_INITIAL={Stage.SETTLE_PREPARE,Stage.SETTLE_COMMIT,Stage.SETTLE_ACK}

def mark(value):
    # Observation operations are independent of success and authority. They
    # cannot inspect an SDK error or change the result of the underlying call.
    try:
        state=_state.get()
        if state is not None and state.active and type(value) is Stage:state.current=value
    except Exception:pass

def transition_stage(event,position):
    """Only fixed boundary labels; event contents are never emitted."""
    try:
        state=_state.get()
        if state is None or not state.active:return
        kind=event.get("kind")
        stages=_RECOVERY if kind=="settle" and state.reconciling else _TRANSITIONS.get(kind)
        state.current=stages[position] if stages is not None else Stage.UNKNOWN
    except Exception:pass

def reconciliation_started():
    try:
        state=_state.get()
        if state is not None and state.active:
            state.reconciling=True
            state.recovery_from=state.current if state.current in _SETTLEMENT_INITIAL else None
            state.current=Stage.RECOVERY_HEAD
    except Exception:pass

def reconciliation_finished():
    try:
        state=_state.get()
        if state is not None and state.active:
            state.reconciling=False
            state.recovery_from=None
    except Exception:pass

def remember_failure():
    """Keep first terminal boundary if cleanup/finally subsequently fails."""
    try:
        state=_state.get()
        if state is not None and state.active and state.first is None:
            state.first=state.current
            state.first_recovery_from=state.recovery_from
    except Exception:pass

@contextmanager
def observe_failure(enabled):
    # Best-effort setup/restore are part of the observer, not the guarded
    # execution. In particular, even a broken observation store cannot
    # prevent the original body from running or mask its exception.
    state=None;token=None;installed=False;suspended=None
    try:
        state=_State() if enabled is True else None
        token=_state.set(state);installed=True
    except Exception:
        if state is not None:
            try:state.active=False
            except Exception:pass
        state=None
        try:
            token=_state.set(None);installed=True
        except Exception:
            # A failed nested setup must not annotate an outer observer.
            try:
                prior=_state.get()
                if type(prior) is _State and prior.active:
                    prior.active=False;suspended=prior
            except Exception:pass
    try:
        yield
    except Exception:
        if state is not None:
            remember_failure()
            # Log only enums; never the exception, its arguments or object
            # data. A failed observation sink cannot replace the failure.
            try:
                row={"schema":1,"stage":state.first.value if state.first is not None else Stage.UNKNOWN.value}
                if state.first_recovery_from in _SETTLEMENT_INITIAL:
                    row["settlement_initial_stage"]=state.first_recovery_from.value
                print(json.dumps({"experiment_failure_stage":row},sort_keys=True,separators=(",",":")),file=sys.stderr,flush=True)
            except Exception:pass
        raise
    finally:
        if state is not None:
            try:state.active=False
            except Exception:pass
        if installed:
            try:_state.reset(token)
            except Exception:
                # The abandoned object is inactive even if cleanup is broken.
                try:_state.set(None)
                except Exception:pass
        if suspended is not None:
            try:suspended.active=True
            except Exception:pass
