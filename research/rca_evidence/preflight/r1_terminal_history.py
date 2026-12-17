"""Exact policy for the FIRST R1 pair block only. No I/O, writes or launcher.

The older row is immutable: failure does not mean zero usage.  If release
attestation succeeds, append one terminal *annotation* atomically with a new
claim.  It records no provider usage and contributes no second debit; the
existing maximum row remains in the cumulative sum. No other open prior
or additional release is covered. Older, unadapted guards reject the result.

Requires independently checked single-attempt and model bounds plus normal
native execution gates; an event is NOT itself authorization for a paid run.
"""
from hashlib import sha1, sha256
import json
import re

from continuous_closed_prefix import prior_closed

SOURCE = "b02d4f0da77a4efb2886eb9162bc2887e41c0b55"
FIRST = "82a29548105c87062ddf35c4cd64410e996e6a58cf5d0d50d36dfab10c840c46"
COHORT = "271f22d781fb3baa40dbc4485b2f2a00b657093996944d5ceb1632d6895cbc86"
ORDER = tuple((case, arm) for case in ("boutique/performance/22", "boutique/codedefect/48")
              for arm in ("native_cdea", "native_baseline"))
LIMIT = 30_000_000
MAXIMUM = 1_385_024
CARRIED = 3_902_732
BLOB = "ffcc669305be462d6f79c4d45fa898fbb783de76"
PREFIX = "be94e126d8aaf940b9b566799289c8a5e4a1ec93e1eb565bc55605619832ef46"
ENVELOPE = "4851d9494a8f94efdb3214bff34228ac3196b4dae699d74f3f60e00891c5108b"
LEGACY = "41d30306adb0940eb288f0f1f7ad29bd14dee6a1a98c60b0ec3a880284e0ac8e"
N = 12
ATTESTATION = "6f5b851b0f814c51e396d2125eb4ef9fac8800a343b32ac7ec0416faa81b0c31"


def digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def blob(document):
    data = json.dumps(document, sort_keys=True, allow_nan=False).encode()
    return sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def evidence():
    return dict(
        policy="historical_attempt_failed_debit_held_v1", prior_sha=BLOB,
        history_sha256=PREFIX, envelope_sha256=ENVELOPE,
        origin=dict(batch_index=11, arm_index=0, row_index=0, plan=LEGACY,
                    pair=["boutique/codedefect/21", "native_cdea_asrs"],
                    run="49328186981", attempt=1, job=151790579825,
                    source="e5b6fc94600e523fa5c04b1cd1c85c06e4b44b54",
                    result="completed/failure", job_end="2026-12-14T15:58:53Z",
                    wire_sha256="0e89775244a97347cb9310a52f27b406b71cbafe4e72295c75061846744ab81c"),
        bound=dict(model="qwen3.8-flash", region="cn-beijing", max_requests=1,
                   automatic_retries=0, wire_max_tokens=16384, enable_thinking=False,
                   spec="https://help.aliyun.com/zh/model-studio/qwen3-8-flash",
                   spec_date="2026-12-08", input=991808, output=131072, thinking=262144),
        disposition="failed_unscored_no_retry", actual_usage=None, provider_settled=False,
        retained_row_debit=MAXIMUM, additional_debit=0, credit=0,
        first_claim=dict(plan=FIRST, frozen=SOURCE, cohort=COHORT, attempt=1, limit=LIMIT))


def event():
    return {"evidence": evidence(), "sha256": ATTESTATION}


def require(ok):
    if not ok:
        from route_cdea_live_guard import Denied
        raise Denied("R1 recovery contract mismatch")


def check_plan(plan):
    require(plan.get("plan_id") == FIRST and plan.get("code_revision") == SOURCE
            and plan.get("cohort_sha256") == COHORT
            and digest({k:v for k,v in plan.items() if k != "plan_id"}) == FIRST
            and tuple((a["case"], arm) for a in plan["assignments"] for arm in a["arms"]) == ORDER)


def check_prefix(document, prefix, plan):
    from route_cdea_live_guard import FROZEN, PLAN, RESERVE
    require(FROZEN == SOURCE and PLAN == plan == FIRST and prefix == PREFIX and RESERVE == MAXIMUM)
    require(isinstance(document, dict) and isinstance(document.get("batches"), list))
    batches = document["batches"]
    require(len(batches) in (N, N + 1))
    past = batches[:N]
    prior = {k:v for k,v in document.items() if k != "terminal_events"}
    prior["batches"] = past
    require(digest(prior) == ENVELOPE and digest(past) == PREFIX and blob(prior) == BLOB)
    require(digest(evidence()) == ATTESTATION)
    b = evidence()["bound"]
    require((b["input"] + b["output"] + b["thinking"]) * b["max_requests"] == MAXIMUM)
    require(sum(r["charge"] for p in past for r in p["rows"]) == CARRIED)
    require([(i, j) for i,p in enumerate(past) for j,r in enumerate(p["rows"])
             if r["settled"] is not True] == [(11, 0)])
    require(past[-1]["rows"] == [dict(arm=0, charge=MAXIMUM, settled=False)])
    require(not any(tuple(a["pair"]) in ORDER for p in past for a in p["arms"]))
    if len(batches) == N:
        require("terminal_events" not in document)
    else:
        require(digest(document.get("terminal_events")) == digest([event()]))
        check_current(batches[-1])


def check_current(batch):
    require(isinstance(batch, dict) and set(batch) == {"arms","rows","identity"})
    who, arms, rows = batch["identity"], batch["arms"], batch["rows"]
    require(isinstance(who, dict) and isinstance(who.get("run"), str)
            and re.fullmatch("[1-9][0-9]*", who["run"]))
    require(digest(who) == digest(dict(plan=FIRST, run=who["run"], attempt=1,
                                      limit=LIMIT, expected_arms=len(ORDER))))
    require(isinstance(arms, list) and isinstance(rows, list) and len(arms) <= len(ORDER))
    for i, a in enumerate(arms):
        require(isinstance(a,dict) and set(a) == {"pair","state"} and a["pair"] in (ORDER[i],list(ORDER[i])))
        require(a["state"] == "complete" or (i == len(arms)-1 and a["state"] in
                                             ("active","execution_transport_failure","execution_token_cap")))
    counts = [0]*len(arms)
    previous = -1
    for j, row in enumerate(rows):
        require(isinstance(row,dict) and set(row) == {"arm","charge","settled"})
        i = row["arm"]
        require(type(i) is int and previous <= i < len(arms) and i >= 0
                and type(row["charge"]) is int and 0 < row["charge"] <= MAXIMUM
                and type(row["settled"]) is bool)
        if not row["settled"]:
            require(row["charge"] == MAXIMUM and j == len(rows)-1 and i == len(arms)-1
                    and arms[i]["state"] in ("active","execution_transport_failure"))
        previous = i
        counts[i] += 1
    require(all(n > 0 or a["state"] != "complete" for n,a in zip(counts, arms)))


def transition(old, value):
    """Precisely one claim, begin, final, reserve, or settlement (no row rewrites)."""
    check_current(value)
    a, r = value["arms"], value["rows"]
    if old is None:
        require(not a and not r)
        return
    require(old["identity"] == value["identity"])
    arms, rows = old["arms"], old["rows"]
    if len(a) == len(arms)+1:
        require(a[:-1] == arms and a[-1]["state"] == "active" and rows == r)
        return
    require(arms and arms[-1]["state"] == "active")
    i = len(arms)-1
    if a != arms:
        require(len(a) == len(arms) and a[:-1] == arms[:-1] and rows == r)
        return
    held = dict(arm=i, charge=MAXIMUM, settled=False)
    if len(r) == len(rows)+1:
        require(r[:-1] == rows and r[-1] == held)
        return
    require(rows and len(rows) == len(r) and rows[-1] == held and rows[:-1] == r[:-1]
            and r[-1]["arm"] == i and r[-1]["settled"] is True)


def confirm(version, doc):
    require(version == blob(doc))
    if len(doc["batches"]) == N:
        require(version == BLOB)
