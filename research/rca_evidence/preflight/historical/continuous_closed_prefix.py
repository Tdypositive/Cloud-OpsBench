"""Admit only the precisely attested settled partial predecessor, without edits."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json

PREFIX="4d1c8a8de26fd6028cdae2a49a8189a1030b8c759edc72ce611b4a6f89f8f52b"
PLAN="ab0fd40467a664a9b11a1e91b14a4116c9787653f37a6e7ca5da2d29510afe16"
CAP=30_000_000
SECOND="c829d809968c4326774e93f161b3ec81200bd265b16f330f1cf05a22e9a76be7"
SECOND_PLAN="d0bdcee74f98d0d24193744408f46349b49d0b60c902b9d04bd9308903a92027"
OLD_PAIRS=[["boutique/infrastructure/13",arm] for arm in ("native_cdea_asrs","native_baseline","native_cdea")]

def digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()

def first_closed(batch,history,target):
    if target==PLAN or len(history)!=1 or history[0]!=batch or digest(history)!=PREFIX:
        return False
    identity=batch["identity"]
    rows=batch["rows"]
    return (identity==dict(plan=PLAN,limit=CAP,run="49280785743",attempt=1,expected_arms=6)
        and batch["arms"]==[dict(pair=pair,state=state) for pair,state in zip(OLD_PAIRS,("complete","complete","execution_transport_failure"))]
        and len(rows)==27 and Counter(x["arm"] for x in rows)=={0:9,1:13,2:5}
        and all(r["settled"] is True and type(r["charge"]) is int and r["charge"]>0 for r in rows)
        and sum(r["charge"] for r in rows)==349945)

def prior_closed(batch,history,target):
    if len(history)==10:
        return code_transport_batch_closed(batch,history,target)
    if len(history)==1:
        return first_closed(batch,history,target)
    if (len(history)!=2 or history[-1]!=batch or digest(history)!=SECOND or target in (PLAN,SECOND_PLAN)
            or not first_closed(history[0],history[:1],target)):
        return False
    return (batch["identity"]==dict(plan=SECOND_PLAN,limit=CAP,run="49286748719",attempt=1,expected_arms=3)
            and batch["arms"]==[dict(pair=["boutique/codedefect/47","native_cdea_asrs"],state="execution_transport_failure")]
            and len(batch["rows"])==7 and all(r["settled"] is True and r["arm"]==0 for r in batch["rows"])
            and sum(r["charge"] for r in batch["rows"])==96998)

def add_gate_telemetry(text):
    anchor="            except Exception:\n                try:"
    if text.count(anchor)!=1:
        raise ValueError("Unknown gateway telemetry seam")
    return text.replace(anchor,'''            except Exception as exc:
                reasons={
                    "Unrecognized request shape", "Request differs from frozen diagnostic route",
                    "Ledger compare-and-swap unconfirmed; no retry", "Ledger read unavailable",
                    "Durable reservation not confirmed", "Reservation would exceed cumulative night cap",
                    "Incomplete or unexpected usage/response; full reservation retained",
                    "Provider returned non-200", "Reservation lost before settlement"}
                cause=str(exc) if type(exc) is Denied and str(exc) in reasons else type(exc).__name__
                print("CONTINUOUS_GUARD_FAILURE "+json.dumps(dict(arm_index=index,cause=cause)),flush=True)
                try:''')

def verify(plan,history,out):
    from route_cdea_live_guard import Denied, FixtureCAS, RESERVE, freeze_identity
    from night_journal import audit, SharedStore, NightLedger, PATH
    targets=freeze_identity(plan)
    assert len(targets)==3 and {c for c,_ in targets}=={"boutique/codedefect/47"}
    pid=plan["plan_id"]
    prior, current = audit(history,PREFIX,plan=pid)
    assert current is None and prior_closed(prior[0],prior,pid)
    assert not prior_closed(prior[0],prior,PLAN)
    def deny(call):
        try: call()
        except Denied: return
        raise AssertionError("Fixture should fail closed")
    changed=deepcopy(history)
    changed["batches"][0]["rows"][-1].update(settled=False,charge=RESERVE)
    deny(lambda:audit(changed,digest(changed["batches"]),plan=pid))
    altered=deepcopy(history)
    altered["batches"][0]["rows"][-1]["charge"]+=1
    deny(lambda:audit(altered,digest(altered["batches"]),plan=pid))
    class Store(FixtureCAS):
        url="fixture/contents/"+PATH
    store=Store()
    store.save(0,history)
    shared=SharedStore(store,PREFIX)
    shared.ready()
    ledger=NightLedger(shared,plan,limit=CAP,run="99999",attempt=1)
    ledger.claim()
    assert ledger.summary()["night_prior"]==349945
    assert ledger.summary()["night_total"]==349945
    _,current_doc=store.read()
    assert current_doc["batches"][:-1]==history["batches"]
    result=dict(provider_calls=0,cap=CAP,plan=pid,prior=PREFIX,prior_used=349945,unsettled=0,
        unchanged_prefix=True,only_originally_unstarted_arms=True,mutations_and_unsettled_denied=True)
    out.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print("CONTINUOUS_RESUME_PROOF "+json.dumps(result,sort_keys=True))

def verify_remaining(plan,history,out):
    from route_cdea_live_guard import Denied, FixtureCAS, RESERVE, freeze_identity
    from night_journal import audit, SharedStore, NightLedger, PATH
    targets=freeze_identity(plan)
    assert set(targets)=={("boutique/codedefect/47","native_baseline"),("boutique/codedefect/47","native_cdea")}
    pid=plan["plan_id"]
    prior,current=audit(history,SECOND,plan=pid)
    assert current is None and prior_closed(prior[-1],prior,pid)
    assert not prior_closed(prior[-1],prior,SECOND_PLAN)
    def deny(call):
        try: call()
        except Denied: return
        raise AssertionError("Fixture should fail closed")
    changed=deepcopy(history)
    changed["batches"][-1]["rows"][-1].update(settled=False, charge=RESERVE)
    deny(lambda:audit(changed,digest(changed["batches"]),plan=pid))
    altered=deepcopy(history)
    altered["batches"][-1]["rows"][-1]["charge"]+=1
    deny(lambda:audit(altered,digest(altered["batches"]),plan=pid))
    class Store(FixtureCAS):
        url="fixture/contents/"+PATH
    store=Store()
    store.save(0,history)
    shared=SharedStore(store,SECOND)
    shared.ready()
    ledger=NightLedger(shared,plan,limit=CAP,run="99999",attempt=1)
    ledger.claim()
    assert ledger.summary()["night_prior"]==446943 and ledger.summary()["night_total"]==446943
    _,current_doc=store.read()
    assert current_doc["batches"][:-1]==history["batches"]
    result=dict(provider_calls=0,cap=CAP,plan=pid,prior=SECOND,prior_used=446943,unsettled=0,
        unchanged_prefix=True,only_originally_unstarted_arms=True,mutations_and_unsettled_denied=True)
    out.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print("CONTINUOUS_REMAINING_PAIR_PROOF "+json.dumps(result,sort_keys=True))

THIRD="c03489a894108d221e7c36630fc29027b34c00db79f0909b364b7987b26b7e55"
def verify_fresh(plan,history,out):
    from route_cdea_live_guard import Denied, FixtureCAS, RESERVE, freeze_identity
    from night_journal import audit, SharedStore, NightLedger, PATH
    targets=freeze_identity(plan)
    cases={c for c,_ in targets}
    assert len(cases)==2 and len(targets)==4 and set(plan["arms"])=={"native_baseline","native_cdea"}
    assert all(c.startswith("boutique/codedefect/") and c!="boutique/codedefect/47" for c in cases)
    pid=plan["plan_id"]
    prior,current=audit(history,THIRD,plan=pid)
    assert current is None and len(prior)==3 and prior_closed(prior[1],prior[:2],pid)
    assert prior[2]["identity"]["run"]=="49290533765" and all(x["state"]=="complete" for x in prior[2]["arms"])
    assert all(row["settled"] for batch in prior for row in batch["rows"]) and sum(row["charge"] for batch in prior for row in batch["rows"])==687971
    altered=deepcopy(history)
    altered["batches"][-1]["rows"][-1].update(settled=False,charge=RESERVE)
    try: audit(altered,THIRD,plan=pid)
    except Denied: pass
    else: raise AssertionError("Uncertain prior decision allowed")
    assert set(targets).isdisjoint({tuple(row["pair"]) for batch in prior for row in batch["arms"]})
    class Store(FixtureCAS):
        url="fixture/contents/"+PATH
    store=Store()
    store.save(0,history)
    shared=SharedStore(store,THIRD)
    shared.ready()
    ledger=NightLedger(shared,plan,limit=CAP,run="99999",attempt=1)
    ledger.claim()
    assert ledger.summary()["night_prior"]==687971 and ledger.summary()["night_total"]==687971
    _,document=store.read()
    assert document["batches"][:-1]==history["batches"]
    result=dict(provider_calls=0,cap=CAP,plan=pid,prior=THIRD,prior_used=687971,unsettled=0,
        unchanged_prefix=True,only_originally_unstarted_arms=True,mutations_and_unsettled_denied=True)
    out.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print("CONTINUOUS_FRESH_SOURCE_PROOF "+json.dumps(result,sort_keys=True))

SIXTH="141add9e8635fb2f05783b18b057ef9e125e05b0d53c4c1b9da6d65e6ccabffa"
def verify_joint(plan,history,out):
    from route_cdea_live_guard import Denied, FixtureCAS, RESERVE, freeze_identity
    from night_journal import audit, SharedStore, NightLedger, PATH
    pairs=freeze_identity(plan)
    cases={c for c,_ in pairs}
    assert len(cases)==2 and len(pairs)==4 and set(plan["arms"])=={"native_cdea","native_cdea_asrs"}
    assert {c.split("/")[1] for c in cases}=={"service","codedefect"}
    pid=plan["plan_id"]
    prior,current=audit(history,SIXTH,plan=pid)
    assert current is None and len(prior)==6 and prior_closed(prior[1],prior[:2],pid)
    assert prior[-1]["identity"]["run"]=="49300531695"
    assert all(row["settled"] for batch in prior for row in batch["rows"]) and sum(row["charge"] for batch in prior for row in batch["rows"])==1038470
    assert cases.isdisjoint({row["pair"][0] for batch in prior for row in batch["arms"]})
    altered=deepcopy(history)
    altered["batches"][-1]["rows"][-1].update(settled=False,charge=RESERVE)
    try: audit(altered,SIXTH,plan=pid)
    except Denied: pass
    else: raise AssertionError("Uncertain prior settlement allowed")
    class Store(FixtureCAS):
        url="fixture/contents/"+PATH
    store=Store()
    store.save(0,history)
    shared=SharedStore(store,SIXTH)
    shared.ready()
    ledger=NightLedger(shared,plan,limit=CAP,run="99999",attempt=1)
    ledger.claim()
    assert ledger.summary()["night_prior"]==ledger.summary()["night_total"]==1038470
    _,document=store.read()
    assert document["batches"][:-1]==history["batches"]
    result=dict(provider_calls=0,cap=CAP,plan=pid,prior=SIXTH,prior_used=1038470,unsettled=0,
        unchanged_prefix=True,only_originally_unstarted_arms=True,mutations_and_unsettled_denied=True)
    out.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print("CONTINUOUS_JOINT_PROOF "+json.dumps(result,sort_keys=True))

SEVENTH = "c4178eb0085018243b36adededa52c08ac484dd49ccba58344ab8f4f65c0b94c"

def verify_named_pair(plan,history,out):
    from route_cdea_live_guard import Denied, FixtureCAS, RESERVE, freeze_identity
    from night_journal import audit, SharedStore, NightLedger, PATH
    pairs=freeze_identity(plan)
    cases={c for c,_ in pairs}
    assert len(cases)==2 and len(pairs)==4 and set(plan["arms"])=={"native_baseline","native_cdea"}
    assert {c.split("/")[1] for c in cases}=={"service"}
    pid=plan["plan_id"]
    prior,current=audit(history,SEVENTH,plan=pid)
    assert current is None and len(prior)==7 and prior_closed(prior[1],prior[:2],pid)
    assert prior[-1]["identity"]["run"]=="49302401308"
    assert all(row["settled"] for batch in prior for row in batch["rows"]) and sum(row["charge"] for batch in prior for row in batch["rows"])==1689354
    assert cases.isdisjoint({row["pair"][0] for batch in prior for row in batch["arms"]})
    altered=deepcopy(history)
    altered["batches"][-1]["rows"][-1].update(settled=False,charge=RESERVE)
    try: audit(altered,SEVENTH,plan=pid)
    except Denied: pass
    else: raise AssertionError("Uncertain prior settlement allowed")
    class Store(FixtureCAS):
        url="fixture/contents/"+PATH
    store=Store()
    store.save(0,history)
    shared=SharedStore(store,SEVENTH)
    shared.ready()
    ledger=NightLedger(shared,plan,limit=CAP,run="99999",attempt=1)
    ledger.claim()
    assert ledger.summary()["night_prior"]==ledger.summary()["night_total"]==1689354
    _,document=store.read()
    assert document["batches"][:-1]==history["batches"]
    result=dict(provider_calls=0,cap=CAP,plan=pid,prior=SEVENTH,prior_used=1689354,unsettled=0,
        unchanged_prefix=True,only_originally_unstarted_arms=True,mutations_and_unsettled_denied=True)
    out.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print("CONTINUOUS_NAMED_PAIR_PROOF "+json.dumps(result,sort_keys=True))

EIGHTH = "c8657effdd06dd8b2afb96f9fc358b5cc66d17c883c5c9f18d30211bba0fe4da"

def verify_positive_named_pair(plan,history,out):
    from route_cdea_live_guard import Denied, FixtureCAS, RESERVE, freeze_identity
    from night_journal import audit, SharedStore, NightLedger, PATH
    pairs=freeze_identity(plan)
    cases={c for c,_ in pairs}
    assert len(cases)==2 and len(pairs)==4 and set(plan["arms"])=={"native_baseline","native_cdea"}
    assert {c.split("/")[1] for c in cases}=={"service"}
    pid=plan["plan_id"]
    prior,current=audit(history,EIGHTH,plan=pid)
    assert current is None and len(prior)==8 and prior_closed(prior[1],prior[:2],pid)
    assert prior[-1]["identity"]["run"]=="49310303067"
    assert all(row["settled"] for batch in prior for row in batch["rows"]) and sum(row["charge"] for batch in prior for row in batch["rows"])==1973854
    assert cases.isdisjoint({row["pair"][0] for batch in prior for row in batch["arms"]})
    altered=deepcopy(history)
    altered["batches"][-1]["rows"][-1].update(settled=False,charge=RESERVE)
    try: audit(altered,EIGHTH,plan=pid)
    except Denied: pass
    else: raise AssertionError("Uncertain prior settlement allowed")
    class Store(FixtureCAS):
        url="fixture/contents/"+PATH
    store=Store()
    store.save(0,history)
    shared=SharedStore(store,EIGHTH)
    shared.ready()
    ledger=NightLedger(shared,plan,limit=CAP,run="99999",attempt=1)
    ledger.claim()
    assert ledger.summary()["night_prior"]==ledger.summary()["night_total"]==1973854
    _,document=store.read()
    assert document["batches"][:-1]==history["batches"]
    result=dict(provider_calls=0,cap=CAP,plan=pid,prior=EIGHTH,prior_used=1973854,unsettled=0,
        unchanged_prefix=True,only_originally_unstarted_arms=True,mutations_and_unsettled_denied=True)
    out.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print("CONTINUOUS_POSITIVE_NAMED_PAIR_PROOF "+json.dumps(result,sort_keys=True))

NINTH = "200883054c7c3281a0eb23f08aace8f9d57c55395b60720015519170cb60adce"

def verify_asrs_code_pair(plan,history,out):
    from route_cdea_live_guard import Denied, FixtureCAS, RESERVE, freeze_identity
    from night_journal import audit, SharedStore, NightLedger, PATH
    pairs=freeze_identity(plan)
    cases={c for c,_ in pairs}
    assert len(cases)==2 and len(pairs)==4 and set(plan["arms"])=={"native_cdea","native_cdea_asrs"}
    assert {c.split("/")[1] for c in cases}=={"codedefect"}
    pid=plan["plan_id"]
    prior,current=audit(history,NINTH,plan=pid)
    assert current is None and len(prior)==9 and prior_closed(prior[1],prior[:2],pid)
    assert prior[-1]["identity"]["run"]=="49314966577"
    assert all(row["settled"] for batch in prior for row in batch["rows"]) and sum(row["charge"] for batch in prior for row in batch["rows"])==2299263
    assert cases.isdisjoint({row["pair"][0] for batch in prior for row in batch["arms"]})
    altered=deepcopy(history)
    altered["batches"][-1]["rows"][-1].update(settled=False,charge=RESERVE)
    try: audit(altered,NINTH,plan=pid)
    except Denied: pass
    else: raise AssertionError("Uncertain prior settlement allowed")
    class Store(FixtureCAS):
        url="fixture/contents/"+PATH
    store=Store()
    store.save(0,history)
    shared=SharedStore(store,NINTH)
    shared.ready()
    ledger=NightLedger(shared,plan,limit=CAP,run="99999",attempt=1)
    ledger.claim()
    assert ledger.summary()["night_prior"]==ledger.summary()["night_total"]==2299263
    _,document=store.read()
    assert document["batches"][:-1]==history["batches"]
    result=dict(provider_calls=0,cap=CAP,plan=pid,prior=NINTH,prior_used=2299263,unsettled=0,
        unchanged_prefix=True,only_originally_unstarted_arms=True,mutations_and_unsettled_denied=True)
    out.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print("CONTINUOUS_ASRS_CODE_PAIR_PROOF "+json.dumps(result,sort_keys=True))

LATEST_PARTIAL = "45bc306b53caba15809d1fdc8f465de18b5d0948c744bf56ee91b85f786aabd6"
LATEST_PARTIAL_PLAN = "65ac568c554d7cc512c76e449adde4f0b8a99016c943a0dcd71b29ca299d52e3"

def code_transport_batch_closed(batch,history,target):
    if len(history)!=10 or batch!=history[-1] or target==LATEST_PARTIAL_PLAN or digest(history)!=LATEST_PARTIAL:
        return False
    return (batch["identity"]==dict(plan=LATEST_PARTIAL_PLAN,limit=CAP,run="49319941833",attempt=1,expected_arms=4)
            and batch["arms"]==[dict(pair=["boutique/codedefect/96","native_cdea"],state="complete"),
                                dict(pair=["boutique/codedefect/96","native_cdea_asrs"],state="execution_transport_failure")]
            and len(batch["rows"])==10 and Counter(r["arm"] for r in batch["rows"])=={0:4,1:6}
            and all(r["settled"] is True and type(r["charge"]) is int and r["charge"]>0 for r in batch["rows"])
            and sum(r["charge"] for r in batch["rows"])==91758)

def verify_asrs_unstarted_code(plan,history,out):
    from route_cdea_live_guard import Denied, FixtureCAS, RESERVE, freeze_identity
    from night_journal import audit, SharedStore, NightLedger, PATH
    pairs=freeze_identity(plan)
    cases={c for c,_ in pairs}
    assert cases=={"boutique/codedefect/21"} and len(pairs)==2 and set(plan["arms"])=={"native_cdea","native_cdea_asrs"}
    assert {c.split("/")[1] for c in cases}=={"codedefect"}
    pid=plan["plan_id"]
    prior,current=audit(history,LATEST_PARTIAL,plan=pid)
    assert current is None and len(prior)==10 and prior_closed(prior[1],prior[:2],pid)
    assert prior[-1]["identity"]["run"]=="49319941833" and code_transport_batch_closed(prior[-1],prior,pid)
    assert all(row["settled"] for batch in prior for row in batch["rows"]) and sum(row["charge"] for batch in prior for row in batch["rows"])==2391021
    assert cases.isdisjoint({row["pair"][0] for batch in prior for row in batch["arms"]})
    altered=deepcopy(history)
    altered["batches"][-1]["rows"][-1].update(settled=False,charge=RESERVE)
    try: audit(altered,LATEST_PARTIAL,plan=pid)
    except Denied: pass
    else: raise AssertionError("Uncertain prior settlement allowed")
    class Store(FixtureCAS):
        url="fixture/contents/"+PATH
    store=Store()
    store.save(0,history)
    shared=SharedStore(store,LATEST_PARTIAL)
    shared.ready()
    ledger=NightLedger(shared,plan,limit=CAP,run="99999",attempt=1)
    ledger.claim()
    assert ledger.summary()["night_prior"]==ledger.summary()["night_total"]==2391021
    _,document=store.read()
    assert document["batches"][:-1]==history["batches"]
    result=dict(provider_calls=0,cap=CAP,plan=pid,prior=LATEST_PARTIAL,prior_used=2391021,unsettled=0,
        unchanged_prefix=True,only_originally_unstarted_arms=True,mutations_and_unsettled_denied=True)
    out.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n")
    print("CONTINUOUS_ASRS_UNSTARTED_PROOF "+json.dumps(result,sort_keys=True))
