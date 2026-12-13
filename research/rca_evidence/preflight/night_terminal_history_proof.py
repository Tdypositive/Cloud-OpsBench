"""Prove the exact terminal exception with authenticated archived result metadata."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import night_terminal_history as h
import night_journal as original
from route_cdea_live_guard import Denied, RESERVE

END="2026-12-14T04:00:00Z"
FUTURE="f"*64


def reject(fn):
    try:
        fn()
    except Denied:
        return
    raise AssertionError("Expected fail-closed terminal history denial")


def main(ledger_path,results,archive):
    d=json.loads(ledger_path.read_text())
    latest=d["batches"][:4]
    assert len(d["batches"])==len(latest)==4
    assert d["limit"]==h.CAP and d["expires"]==END and h.digest(latest)==h.HISTORY
    assert h.known_closed_terminal(latest[-1],latest,FUTURE)
    result=json.loads((results/"verified-summary.json").read_text())
    budget=json.loads((results/"budget-summary.json").read_text())
    meta=json.loads((archive/"archive-report.json").read_text())
    assert result["plan_id"]==budget["plan_id"]==h.FAILED_PLAN
    assert str(result["run_id"])==h.FAILED_RUN and result["attempt"]==1
    assert result["complete"] is False and result["diagnoses_execution_complete"]==3
    assert result["unchanged_official_score_scope"]=="official_evaluator_unchanged_native_main_traces_development_only"
    assert result["budget"]==budget and budget["requests_reserved"]==budget["requests_settled"]==h.N
    assert budget["provider_usage_unknown_reservations"]==0 and budget["night_prior"]==h.PRIOR_TOTAL
    assert budget["night_total"]==h.TOTAL and budget["journal_digest"]==h.HISTORY
    assert budget["cutoff_utc"]==END and budget["execution_limit_tokens"]==h.CAP
    assert budget["conservative_tokens"]==h.BATCH_CHARGE and budget["arms"]==latest[-1]["arms"]
    failed=[row for row in result["execution"] if row["execution_status"]!="complete"]
    assert len(failed)==1 and (failed[0]["case"],failed[0]["arm"])==h.FAILED_PAIR
    assert failed[0]["execution_status"]==failed[0]["execution_reason"]==h.STATUS
    assert failed[0]["paired_status"]=="provider_halt"
    assert meta["completed"]["encrypted"] and meta["completed"]["archive_sha256"]==h.COMPLETED_SEAL
    assert meta["interrupted"]["encrypted"] and meta["interrupted"]["archive_sha256"]==h.INTERRUPTED_SEAL
    assert meta["completed"]["complete_arms"]==3 and meta["interrupted"]["complete_arms"]==1
    reject(lambda:original.audit(d,h.HISTORY,plan=FUTURE))
    source=Path(original.__file__).read_text()
    namespace={"__name__":"proved_night_guard"}
    exec(compile(h.amend_verified_source(source),"<proved_night_guard>","exec"),namespace)
    audit=namespace["audit"]
    assert audit(d,h.HISTORY,plan=FUTURE)==(latest,None)
    reject(lambda:audit(d,h.HISTORY,plan=h.FAILED_PLAN))
    assert not h.distinct_retry_scope(FUTURE,(h.FAILED_PAIR,))
    for variant in ("active","unknown_failure","unsettled","changed_charge","missing_arm",
                    "changed_history","duplicate_run","duplicate_plan","extra_old_partial"):
        wrong=deepcopy(d)
        old=wrong["batches"][-1]
        if variant=="active":
            old["arms"][-1]["state"]="active"
        elif variant=="unknown_failure":
            old["arms"][-1]["state"]="unrecorded_failure"
        elif variant=="unsettled":
            old["rows"][-1]["settled"]=False
            old["rows"][-1]["charge"]=RESERVE
        elif variant=="changed_charge":
            old["rows"][-1]["charge"]+=1
        elif variant=="missing_arm":
            old["arms"].pop()
        elif variant=="changed_history":
            wrong["batches"][0]["rows"][0]["charge"]+=1
        elif variant=="duplicate_run":
            old["identity"]["run"]=wrong["batches"][0]["identity"]["run"]
        elif variant=="duplicate_plan":
            old["identity"]["plan"]=wrong["batches"][0]["identity"]["plan"]
        elif variant=="extra_old_partial":
            extra=deepcopy(old)
            extra["identity"].update(plan="c"*64,run="12345")
            wrong["batches"].append(extra)
        reject(lambda:audit(wrong,h.HISTORY,plan=FUTURE))
    current={"identity":{"plan":FUTURE,"limit":h.CAP,"run":"123456","attempt":1,"expected_arms":4},
             "arms":[{"pair":["safe-new-case","native_cdea"],"state":"active"}],
             "rows":[{"arm":0,"charge":RESERVE,"settled":False}]}
    future=dict(d,batches=latest+[current])
    assert audit(future,h.HISTORY,plan=FUTURE)==(latest,current)
    reject(lambda:audit(future,h.HISTORY,plan="d"*64))
    print("TERMINAL_HISTORY_PROOF "+json.dumps(dict(run=h.FAILED_RUN,verified_prefix=h.HISTORY,
         historical_batch_settled=h.N,cumulative_tokens=h.TOTAL,future_plan_distinct=True,
         past_failed_arm_replay_refused=True,unresolved_or_modified_denied=True,allow_exact_old_terminal_only=True,
         expiry_unchanged=END,cap_unchanged=h.CAP,ledger_file_modified=False,provider_calls=0)),flush=True)


if __name__=="__main__":
    main(*(Path(x) for x in sys.argv[1:]))
