"""CAS journal shared by every approved batch in a single research window.

A missing journal is not zero balance. The one empty journal is committed
before preflight. Each release pins the digest of the previous *complete*
append-only prefix. Every live request requires its own durable reservation.
"""
from copy import deepcopy
from datetime import datetime, timezone
import re
import time

from route_cdea_live_guard import Denied, Ledger, PLAN, RESERVE, digest

CAP = 30_000_000
EXPIRES = "2026-12-14T04:00:00Z"
END = int(datetime(2026,12,14,4,tzinfo=timezone.utc).timestamp())
START = int(datetime(2026,12,13,20,39,tzinfo=timezone.utc).timestamp())
CLEANUP = 300
FULL_REQUEST = 335
START_ROOM = 900
PATH = ".github/rca-pilot-ledger/night-20261214-0400.json"


def room(seconds, clock=time.time):
    now = clock()
    if not START <= now < END - seconds:
        raise Denied("Outside authorization window or insufficient time to finish")


def amount(batch):
    return sum(r["charge"] for r in batch["rows"])


def audit(document, prefix, *, plan):
    if (not isinstance(document, dict) or set(document) != {"version","limit","expires","batches"}
            or document.get("version") != 1 or document.get("expires") != EXPIRES
            or document.get("limit") != CAP or not isinstance(document.get("batches"),list)):
        raise Denied("Missing or incompatible shared ledger")
    batches = document["batches"]
    seen, runs = set(), set()
    for i, batch in enumerate(batches):
        who = batch["identity"]
        pid = who["plan"]
        run = who["run"]
        if (not re.fullmatch("[a-f0-9]{64}", pid) or not re.fullmatch("[0-9]+", run)
                or pid in seen or run in runs or who["limit"] != CAP or who["attempt"] != 1):
            raise Denied("Invalid, duplicate or replayed claim")
        seen.add(pid)
        runs.add(run)
        active = i == len(batches)-1 and pid == plan
        arms = batch["arms"]
        if (type(who["expected_arms"]) is not int or who["expected_arms"] <= 0
                or len(arms) > who["expected_arms"] or not active and (
                    len(arms) != who["expected_arms"] or any(a["state"] != "complete" for a in arms))):
            raise Denied("A previous batch did not finish")
        for row in batch["rows"]:
            if (type(row["charge"]) is not int or not 0 < row["charge"] <= RESERVE
                    or type(row["arm"]) is not int or not 0 <= row["arm"] < len(arms)
                    or type(row["settled"]) is not bool
                    or not row["settled"] and (not active or row["charge"] != RESERVE)):
                raise Denied("Prior unresolved or invalid charge")
        if not active and any(not any(r["arm"] == j for r in batch["rows"]) for j in range(len(arms))):
            raise Denied("Unreceipted prior diagnosis")
    if sum(map(amount, batches)) > CAP:
        raise Denied("Night limit exceeded")
    prior = batches[:-1] if plan in seen else batches
    if digest(prior) != prefix or any(b["identity"]["plan"] == plan for b in prior):
        raise Denied("Frozen predecessor does not match shared history")
    return prior, batches[-1] if plan in seen else None


class SharedStore:
    """Adapt the audited per-arm ledger to the current batch of a pinned journal."""
    def __init__(self, store, prefix, *, clock=time.time):
        if not store.url.endswith("/contents/" + PATH):
            raise Denied("Not the single shared journal path")
        self.store, self.prefix, self.clock = store, prefix, clock
        self._snapshot = None

    def snapshot(self):
        version, document = self.store.read()
        if not version or document is None:
            raise Denied("Refuse to bootstrap a missing or inaccessible ledger")
        prior, current = audit(document, self.prefix, plan=PLAN)
        state = version, document, sum(map(amount,prior)), current
        self._snapshot = deepcopy(state)
        return state

    def read(self):
        version, _, _, current = self.snapshot()
        return (version, current) if current is not None else (0,None)

    def ready(self):
        _, _, prior, current = self.snapshot()
        if current is not None or prior + RESERVE > CAP:
            raise Denied("Prior execution or insufficient balance")
        room(START_ROOM, self.clock)

    def save(self, expected, value):
        # Reuse the last immutable read for one write; the underlying SHA
        # CAS remains authoritative. No retry or replacement on conflict.
        base = self._snapshot if self._snapshot is not None else self.snapshot()
        version, document, prior, current = base
        self._snapshot = None
        if current is None:
            if expected != 0 or value["rows"] or value["arms"] or prior + RESERVE > CAP:
                raise Denied("Invalid claim")
            document["batches"].append(value)
            reserve = False
            opening = True
        else:
            if expected != version or value["identity"] != current["identity"]:
                raise Denied("Reservation CAS version or identity mismatch")
            reserve = len(value["rows"]) > len(current["rows"])
            opening = len(value["arms"]) > len(current["arms"])
            document["batches"][-1] = value
        audit(document, self.prefix, plan=PLAN)
        if opening:
            room(START_ROOM, self.clock)
        if reserve:
            room(CLEANUP + FULL_REQUEST, self.clock)
        # Never use create-only semantics. Even the first claim must CAS
        # against the deliberately seeded document on the authorized branch.
        self.store.save(version, document)


class NightLedger(Ledger):
    def __init__(self, store, plan, *, limit, run, attempt):
        if limit != CAP or not isinstance(store, SharedStore):
            raise Denied("Expected shared ledger")
        super().__init__(store, plan, limit=limit, run=run, attempt=attempt)
        self.identity["expected_arms"] = len(self.order)

    def begin(self, pair):
        room(START_ROOM, self.store.clock)
        return super().begin(pair)

    def account(self, i, payload, send, *, retry_count):
        room(CLEANUP + FULL_REQUEST, self.store.clock)
        _, _, prior, current = self.store.snapshot()
        if not current or current["identity"] != self.identity:
            raise Denied("Missing active claim")
        if prior + amount(current) + RESERVE > CAP:
            self.final(i, "execution_token_cap")
            raise Denied("Reservation would exceed cumulative night cap")

        def guarded_send(request):
            # Re-read after CAS, require exactly one outstanding reservation.
            _, _, _, confirmed = self.store.snapshot()
            if (not confirmed or confirmed["identity"] != self.identity
                    or confirmed["arms"][i]["state"] != "active"
                    or [r for r in confirmed["rows"] if not r["settled"]] !=
                        [dict(arm=i, charge=RESERVE, settled=False)]):
                raise Denied("Durable reservation not confirmed")
            room(CLEANUP + FULL_REQUEST, self.store.clock)
            return send(request)

        return super().account(i, payload, guarded_send, retry_count=retry_count)

    def summary(self):
        result = super().summary()
        _, document, prior, current = self.store.snapshot()
        if not current or current["identity"] != self.identity or amount(current) != result["conservative_tokens"]:
            raise Denied("Ledger changed during summary")
        result.update(night_prior=prior, night_total=prior+amount(current),
                      night_remaining=CAP-prior-amount(current), cutoff_utc=EXPIRES,
                      journal_digest=digest(document["batches"]))
        return result
