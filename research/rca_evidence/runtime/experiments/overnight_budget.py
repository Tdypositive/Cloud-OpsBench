"""Fail-closed, cross-run authorization ledger for one development night.

Reserve before sending, not after observing usage. Do not recycle a
reservation after an uncertain outcome or retry an ambiguous GitHub write.
"""
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import base64
import json
import math
import os
import uuid

MODEL = "qwen3.8-flash"
ENDPOINT = "https://dashscope.aliyuncs.com/compatible-mode/v1"
REPO = "Tdypositive/Cloud-OpsBench"
BRANCH = "research/rca-overnight-2026-12-13"
PATH = "research/rca_evidence/records/overnight-2026-12-13-budget.json"
DEADLINE = datetime(2026, 12, 13, tzinfo=timezone.utc)
TOKEN_CAP = 25_000_000
# Bound by the published service maxima, counting thought separately even
# where the provider's output limit already includes it.
REQUEST_RESERVATION = 991_808 + 131_072 + 262_144
SCHEMA = "rca-overnight-2026-12-13-v1"


class BudgetDenied(RuntimeError):
    pass


def empty_ledger():
    return {"schema": SCHEMA, "requests": []}


def validate(ledger):
    if (not isinstance(ledger, dict) or set(ledger) != {"schema", "requests"}
            or ledger["schema"] != SCHEMA or not isinstance(ledger["requests"], list)):
        raise BudgetDenied("Invalid night ledger")
    seen = set()
    for row in ledger["requests"]:
        if not isinstance(row, dict) or set(row) != {"request", "charge", "settled"}:
            raise BudgetDenied("Invalid reservation")
        key, charge, settled = row["request"], row["charge"], row["settled"]
        if (not isinstance(key, str) or len(key) != 32 or key in seen
                or type(charge) is not int or not 0 < charge <= REQUEST_RESERVATION
                or type(settled) is not bool
                or (not settled and charge != REQUEST_RESERVATION)):
            raise BudgetDenied("Invalid reservation")
        seen.add(key)
    total = sum(row["charge"] for row in ledger["requests"])
    if total > TOKEN_CAP:
        raise BudgetDenied("Ledger exceeds night budget")
    return total


class GitHubLedger:
    """An existing file on the isolated branch is a durable CAS journal."""
    def __init__(self, token):
        if not token:
            raise BudgetDenied("GitHub ledger credential missing")
        import httpx
        self.url = f"https://api.github.com/repos/{REPO}/contents/{quote(PATH, safe='/')}"
        self.client = httpx.Client(
            headers={"Authorization": f"Bearer {token}",
                     "Accept": "application/vnd.github+json"},
            timeout=10, follow_redirects=False,
        )

    def close(self):
        self.client.close()

    def read(self):
        res = self.client.get(self.url, params={"ref": BRANCH})
        if res.status_code != 200:
            raise BudgetDenied("Could not read night ledger")
        value = res.json()
        if value.get("encoding") != "base64" or not value.get("sha"):
            raise BudgetDenied("Unexpected GitHub ledger response")
        return value["sha"], json.loads(base64.b64decode(value["content"]))

    def write(self, previous, ledger):
        payload = {"branch": BRANCH, "sha": previous,
                   "message": "Record overnight model budget",
                   "content": base64.b64encode(
                       json.dumps(ledger, sort_keys=True).encode()).decode()}
        res = self.client.put(self.url, json=payload)
        if res.status_code != 200:
            raise BudgetDenied("Night ledger write was not confirmed")


def billed_tokens(usage):
    """Accept complete provider usage only; double-count thought if inclusive."""
    if usage is None:
        return None
    model_dump = getattr(usage, "model_dump", None)
    if model_dump is not None:
        usage = model_dump()
    if not isinstance(usage, dict):
        return None
    details = usage.get("completion_tokens_details")
    if not isinstance(details, dict):
        return None
    prompt, completion, total, thought = (
        usage.get("prompt_tokens"), usage.get("completion_tokens"),
        usage.get("total_tokens"), details.get("reasoning_tokens"))
    if (any(type(n) is not int or n < 0 for n in (prompt, completion, total, thought))
            or total != prompt + completion):
        return None
    charge = total + thought
    return charge if 0 < charge <= REQUEST_RESERVATION else None


def call_with_budget(store, actual, payload, *, endpoint, timeout,
                     now=lambda: datetime.now(timezone.utc)):
    def before_deadline():
        return now() + timedelta(seconds=math.ceil(timeout) + 30) < DEADLINE

    extra = payload.get("extra_body")
    if (payload.get("model") != MODEL or endpoint != ENDPOINT
            or payload.get("stream", False)
            or type(payload.get("n", 1)) is not int or payload.get("n", 1) != 1
            or (extra is not None and extra != {"enable_thinking": False})
            or type(timeout) not in (int, float)
            or not math.isfinite(timeout) or not 0 < timeout <= 300):
        raise BudgetDenied("Request is outside the frozen billable route")
    if not before_deadline():
        raise BudgetDenied("Insufficient time before end of night")

    key = uuid.uuid4().hex
    previous, ledger = store.read()
    if validate(ledger) + REQUEST_RESERVATION > TOKEN_CAP:
        raise BudgetDenied("Request reservation would exceed 25 million tokens")
    ledger["requests"].append({"request": key, "charge": REQUEST_RESERVATION, "settled": False})
    store.write(previous, ledger)

    if not before_deadline():
        raise BudgetDenied("Deadline changed after reserve; no model dispatch")
    result = actual(**payload)  # Unknown outcomes stay fully reserved.
    charge = billed_tokens(getattr(result, "usage", None))
    if charge is not None:
        previous, ledger = store.read()
        validate(ledger)
        target = next((r for r in ledger["requests"] if r["request"] == key), None)
        if target is None or target["settled"] or target["charge"] != REQUEST_RESERVATION:
            raise BudgetDenied("Reservation missing or changed during settlement")
        target.update(charge=charge, settled=True)
        store.write(previous, ledger)
    return result


def guard(actual, *, endpoint, timeout, payload):
    """Only the isolated night workflow opts in; historical runs are unchanged."""
    if os.environ.get("RCA_OVERNIGHT_BUDGET") != "1":
        return actual(**payload)
    if (os.environ.get("GITHUB_REPOSITORY") != REPO
            or os.environ.get("GITHUB_REF") != f"refs/heads/{BRANCH}"
            or os.environ.get("GITHUB_RUN_ATTEMPT") != "1"):
        raise BudgetDenied("Not the first attempt of the isolated night workflow")
    store = GitHubLedger(os.environ.get("RCA_NIGHT_LEDGER_TOKEN", ""))
    try:
        return call_with_budget(store, actual, payload, endpoint=endpoint, timeout=timeout)
    finally:
        store.close()
