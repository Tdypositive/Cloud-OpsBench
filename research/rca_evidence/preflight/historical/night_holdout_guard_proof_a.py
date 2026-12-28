"""Offline-only cross-batch CAS, cutoff and native interception proofs."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from night_anchor import PRIOR
from night_journal import CAP, END, EXPIRES, CLEANUP, FULL_REQUEST, START_ROOM, PATH, NightLedger, SharedStore
from route_cdea_live_guard import Denied, GitHubCAS, FixtureCAS, PLAN, RESERVE, digest
import route_cdea_guard_preflight as fixtures
from route_cdea_guard_preflight import reject, reply_fixture
from route_cdea_authorized_live import WORKFLOW, LIMIT, freeze_identity
from native_main_experiment import ROOT, verify_plan


class Seeded(FixtureCAS):
    def __init__(self, prefix):
        super().__init__()
        self.url = GitHubCAS(None).url
        self.save(0, dict(version=1, expires=EXPIRES, limit=CAP, batches=prefix))


def settled(charge):
    rows = []
    while charge > 0:
        rows.append(dict(charge=min(RESERVE,charge), arm=0, settled=True))
        charge -= rows[-1]["charge"]
    return dict(identity=dict(plan="a"*64, run="1", limit=CAP, attempt=1, expected_arms=1),
                arms=[dict(pair=["elsewhere","earlier"],state="complete")], rows=rows)


def main():
    plan = verify_plan(ROOT, json.loads(Path(sys.argv[1]).read_text()))
    order = freeze_identity(plan)
    assert PLAN == plan["plan_id"] and len(order) == 4 and LIMIT == CAP
    journal = json.loads(Path(sys.argv[2]).read_text())
    assert GitHubCAS(None).url.endswith("/contents/" + PATH) and WORKFLOW == ".github/workflows/unseen-admission-five-rca-night-cdea-release.yml"
    assert journal["expires"] == EXPIRES and journal["limit"] == CAP and digest(journal["batches"]) == PRIOR
    assert sum(r["charge"] for batch in journal["batches"] for r in batch["rows"])==1529825
    from night_terminal_history import known_closed_terminal, FAILED_RUN, HISTORY, distinct_retry_scope
    prefix=journal["batches"][:4]
    assert known_closed_terminal(prefix[-1],prefix,PLAN) and distinct_retry_scope(PLAN,order)
    assert HISTORY=="6527c89e1b4234f36953e9243c6662493e4b60d1be343cd5775931ffded84224"
    now = [END-4000]
    clock = lambda:now[0]
    current = Seeded(journal["batches"])
    SharedStore(current, PRIOR, clock=clock).ready()

    def night(raw, prefix, run="2"):
        return NightLedger(SharedStore(raw,prefix,clock=clock),plan,limit=CAP,run=run,attempt=1)

    def fixture(prior):
        old = [settled(prior)] if prior else []
        raw = Seeded(old)
        ledger = night(raw, digest(old))
        ledger.claim()
        return raw, ledger, ledger.begin(order[0])

    payload = dict(model="qwen3.8-flash",messages=[dict(role="user",content="fixture")],
                   max_tokens=4096,temperature=0.0)
    calls = []
    def send(_):
        calls.append(1)
        return reply_fixture()

    raw, ledger, index = fixture(CAP-RESERVE)
    ledger.account(index,payload,send,retry_count="0")
    assert len(calls)==1 and ledger.summary()["night_total"] == CAP - RESERVE + 21
    reject(lambda:ledger.account(index,payload,send,retry_count="0"))
    assert len(calls)==1 and ledger.summary()["arms"][-1]["state"] == "execution_token_cap"
    assert ledger.summary()["requests_reserved"] == ledger.summary()["requests_settled"] == 1
    reject(lambda:night(raw,digest([]),"3").claim())
    reject(lambda:night(raw,digest(raw.read()[1]["batches"]),"4").claim())
    # Omitted, corrupt, duplicate, stale and unresolved histories cannot be
    # taken as a new allocation, even if a different batch is now proposed.
    reject(lambda:fixture(CAP-RESERVE+1))
    missing = Seeded([])
    missing.value = None
    reject(lambda:night(missing,digest([])).claim())
    old = [settled(10)]
    old[0]["rows"][0].update(settled=False,charge=RESERVE)
    reject(lambda:night(Seeded(old),digest(old)).claim())
    reject(lambda:night(Seeded([settled(10)]),digest([])).claim())

    raw, ledger, index = fixture(0)
    reject(lambda:night(raw,digest([]),"3").claim())
    reject(lambda:ledger.account(index,payload,send,retry_count="1"))
    now[0] = END-CLEANUP-FULL_REQUEST
    reject(lambda:ledger.account(index,payload,send,retry_count="0"))
    assert ledger.summary()["requests_reserved"]==0 and len(calls)==1
    now[0] = END-START_ROOM
    reject(lambda:fixture(0))
    now[0] = END-4000
    save = raw.save
    def spent_time(version,value):
        save(version,value)
        now[0] = END-CLEANUP-FULL_REQUEST
    raw.save = spent_time
    reject(lambda:ledger.account(index,payload,send,retry_count="0"))
    assert ledger.summary()["conservative_tokens"]==RESERVE and len(calls)==1
    assert ledger.summary()["requests_settled"]==0
    now[0] = END-4000
    reject(lambda:ledger.account(index,payload,send,retry_count="0"))
    assert len(calls)==1

    # Actual four fenced native workers over the shared wrapper.
    def adapted(_, p, *, limit, run, attempt):
        assert p==plan and limit==CAP and attempt==1
        return night(current,PRIOR,run="9876543210")
    with TemporaryDirectory() as tmp, patch.object(fixtures,"Ledger",side_effect=adapted):
        root=Path(tmp)
        firewall=root/"firewall"
        firewall.mkdir(mode=0o700)
        (firewall/"sitecustomize.py").write_text(fixtures.CHILD_FIREWALL)
        result=fixtures.run_synthetic(plan,root/"all-four",firewall,limit=CAP)
    assert result["native_workers"]==4 and result["details"]["night_total"] == result["details"]["night_prior"]+84
    assert current.read()[1]["batches"][:-1]==journal["batches"]
    assert current.read()[1]["batches"][:4]==prefix
    proof=dict(held_terminal_run=FAILED_RUN,held_terminal_prefix=HISTORY,historic_rows_unchanged=True,
               failed_plan_and_arm_not_replayable=True,prescreened_batch=0,
               plan_id=PLAN,provider_calls=0,official_cases_scored=0,shared_night_token_cap=CAP,
               frozen_prefix=PRIOR, anchored_prior=result["details"]["night_prior"], shared_native_workers=4, reserve=RESERVE, cutoff=EXPIRES,
               room_before_claim_and_arm=START_ROOM, room_before_reserve_and_post=CLEANUP+FULL_REQUEST,
               cleanup_margin=CLEANUP, prior_balance_enforced=True, no_implicit_bootstrap=True,
               no_replay=True, deadline_after_cas_prevents_dispatch=True,
               unconfirmed_charge_retained=True)
    Path(sys.argv[3]).write_text(json.dumps(proof))
    print("NIGHT_GUARD "+json.dumps(proof))


if __name__=="__main__":
    main()
