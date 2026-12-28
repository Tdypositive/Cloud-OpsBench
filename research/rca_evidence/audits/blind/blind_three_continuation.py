"""Reconcile two separate serial prefixes on the phase 65 schedule. Offline only."""
import json
import os
from pathlib import Path
import sys
import tarfile

from adapters import REPO
from blind_node_review import dump
from blind_three_components import combine
from blind_three_main import inputs, ledger, reconcile, MODEL, RESERVE, ORDER, PAYLOADS
from blind_three_outcomes import analyze, headroom
from blind_three_partial import PID, RUN, partial
from blind_three_suffix import SNAPSHOT, PAYLOADS as SUFFIX
from branch_ledger import SELECT, approval, batch_id, digest, need, paths, oid

NEW = "7bb5869dcfca5bca94370d36c813bae44c8ed7f347793d499a185034a1a038c6"
RUN68 = "51808061914"
AUTH = "999ded1f0dee15d7dbf1ee32c58c209b7b71f50ff5752710bfb2a31ca5710200"


def check_history(events):
    old = [e for e in events if e["plan"] != NEW]
    need(digest(old) == SNAPSHOT and events[:len(old)] == old
         and len(events) > len(old) and all(e["run"] == RUN68 for e in events[len(old):]),
         "Unexpected history or other run")


def archive(path, pid, opening, settlements):
    with tarfile.open(path, "r:gz") as sealed:
        def read(member):
            need(member.isfile() and member.size < 100_000_000, "Invalid archive member")
            return sealed.extractfile(member).read()
        parts = sealed.getmembers()
        outputs = [m for m in parts if m.name == "v2-run/replies.jsonl"]
        need(len(outputs) == 1, "Missing or duplicate replies")
        raw = [json.loads(s) for s in read(outputs[0]).splitlines()]
        receipts = [m for m in parts if not m.isdir() and m.name.startswith("v2-run/receipts/")]
        indexed = {m.name: m for m in receipts}
        need(len(receipts) == len(indexed) == len(settlements) == len(raw),
             "Inconsistent saved responses, receipts or settlements")
        for i, event in enumerate(settlements):
            record = json.loads(read(indexed[f"v2-run/receipts/{pid}-{i}.json"]))
            need(record["branch"] == SELECT and record["opening"] == opening
                 and oid(record["reservation_commit"], 40) and record["confirmed"] == event,
                 "Retained receipt does not match settlement")
    return raw


def read_batch(tmp, act, doc, slots, phase):
    home = Path(paths(SELECT))
    pid, run, payload = (PID, RUN, PAYLOADS) if phase == 66 else (NEW, RUN68, SUFFIX)
    record = act["authorized_plans"][pid]
    def load(part, name):
        return json.loads((home/part/(name+".json")).read_bytes())
    a = load("approvals", pid)
    plan = load("plans", pid)
    grant = load("authority", record["reviewed_authority_ref"])
    need(approval(a, SELECT, pid) == record["approval_sha256"] and digest(grant) == record["reviewed_authority_ref"]
         and record["authority"] == grant["authority"] == "specific-owner-grant"
         and a["auth_id"] == record["auth_id"] == digest(["owner-grant", digest(grant)])
         and a["source_commit"] == record["source_commit"] == grant["source_commit"]
         and a["study_id"] == grant["study"] == plan["study_id"] ==
         digest(dict(schema=1, domain="fixed", payload_sha256=a["slots"]))
         and pid == batch_id(SELECT, a["auth_id"], a["study_id"]) == plan["plan_id"]
         and a["plan_document_sha256"] == digest(plan) and plan["phase"] == phase
         and plan["panel"] == "main" and plan["input_plan"] == grant["input_plan"] == ORDER
         and plan["payload_digest"] == digest(a["slots"]) == payload
         and plan["serial"] is True and plan["retries"] == 0 and plan["temperature"] == 0
         and plan["timeout_seconds"] == a["timeout"] == 300 and plan["max_tokens"] == 16384
         and grant["model"] == MODEL and a["calls"] == grant["calls"] == record["calls"] == len(slots)
         and grant["batch_cap"] == a["batch_cap"] == record["batch_cap"] == 4000000,
         "Registration drift")
    if phase == 68:
        need(digest(a) == AUTH and plan["previous"] == PID and plan["first_position"] == 14
             and plan["last_position"] == 66, "Unexpected continuation")
    events = doc["events"]
    settlements = [e for e in events if e["plan"] == pid and e["kind"] == "settle"]
    raw = archive(tmp/f"event{phase}.tar.gz", pid, doc["opening"], settlements)
    return reconcile(slots, a, events, run, raw)


def main(supplement=None):
    tmp = Path(os.environ["RUNNER_TEMP"])
    slots, _, _ = inputs(tmp/"saved.tar.gz")
    act, doc, balance = ledger()
    check_history(doc["events"])
    old, first = read_batch(tmp, act, doc, slots, 66)
    new, second = read_batch(tmp, act, doc, slots[13:], 68)
    need(first["reserved"] == 13 and first["saved"] == 12 and first["held"] == RESERVE
         and balance["open_new"] == RESERVE + second["held"], "Unexpected holds")
    print("AUDIT68 accounting", dump(dict(prior=first, suffix=second)), flush=True)
    sys.path.insert(0, str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    rows = [r for r, a, *_ in slots if a == "A"]
    labels = {c: load_ground_truth(REPO/"process-label/boutique"/c[0], c[1]) for c in {r["case"] for r in rows}}
    need(len(labels) == 15 and all(v.get("root_cause") and v.get("fault_object")
                                  for v in labels.values()), "Missing label")
    def grades(c, p):
        return prediction_scores([p], labels[c])
    def judge(c, p):
        return bool(grades(c, p)["JRA"])
    home = Path(__file__).resolve().parents[2]
    prior = json.loads((home/"experiments/results/THREE_ARM_FREEZE.json").read_bytes())
    previous = json.loads((home/"experiments/results/THREE_ARM_MAIN_RESULTS.json").read_bytes())
    need(headroom(rows, judge) == prior["headroom"] and
         dump(dict(partial(slots, old, judge), accounting=first)) == dump(previous["results"]),
         "Prior results changed")
    for name, value in {**analyze(slots, old+new, judge), **combine(slots, old, new, grades)}.items():
        print("AUDIT68", name, dump(value))
    if supplement is not None:
        supplement(slots, old+new, judge)


if __name__ == "__main__":
    main()
