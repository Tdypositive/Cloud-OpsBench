"""Bind only the reviewed 100.3 study to its owner grant. No model or journal writes."""
import os
from pathlib import Path
from branch_ledger import (SELECT, REPO, RESERVE, paths, batch_id, digest, canonical,
                           approval, fold, need)
from state_online import make_study, native_spec, native, read, SOURCE


def register(home):
    study = make_study()
    limit, seq, slots = native_spec(native, native.ROOT, study)
    need(study["plan_id"] == os.environ["STUDY"] and limit == 40 and
         len(seq) == 8 and len(slots) == 320 and RESERVE == 1385024, "Unexpected study")
    cap = 5_000_000
    authority = dict(owner=SELECT, authority="specific-owner-grant", study=study["plan_id"],
                     calls=len(slots), batch_cap=cap, source_commit=SOURCE, model=study["model"],
                     scope="2026-12-28 phase 100.3 first batch only. Four independent paired v3 "
                           "diagnoses, traces 30,58,31,17. Only B adds local evidence summary. "
                           "ASRS off. 40 requests and 40 snapshot tools per arm per case maximum. "
                           "320 serial model requests and 5000000 tokens including reservations. "
                           "No retries or substitutions. Successful dry run and ledger preflight required.")
    grant = digest(authority)
    auth = digest(["owner-grant",grant])
    pid = batch_id(SELECT,auth,study["plan_id"])
    plan = dict(kind="native", plan_id=pid, phase="100.3", study=study)
    a = dict(owner=SELECT, repo=REPO, plan=pid, source_commit=SOURCE, auth_id=auth,
             calls=len(slots), batch_cap=cap, reserve=RESERVE, slots=slots, kind="native",
             model=study["model"], timeout=300, study_id=study["plan_id"],
             plan_document_sha256=digest(plan), output_handling="encrypted-new-run-only")
    reg = dict(approval_sha256=approval(a,SELECT,pid), auth_id=auth, authority=authority["authority"],
               reviewed_authority_ref=grant, calls=len(slots), batch_cap=cap, source_commit=SOURCE)
    act, cut, doc = [read(home/(name+".json")) for name in ("activation","opening","journal")]
    fold(doc,cut,SELECT,act["opening_sha256"])
    need(act["legacy_writer_retired"] and pid not in act["authorized_plans"] and not any(
         e["kind"]=="claim" and e["approval"]["study_id"]==a["study_id"] for e in doc["events"]),
         "Registration already exists")
    act["authorized_plans"][pid] = reg
    for sub, key, obj in (("authority",grant,authority), ("approvals",pid,a), ("plans",pid,plan)):
        with (home/sub/(key+".json")).open("xb") as f:
            f.write(canonical(obj))
    (home/"activation.json").write_bytes(canonical(act))
    print("Registered",pid,study["plan_id"],len(slots),cap)


if __name__ == "__main__":
    register(Path(os.environ["GITHUB_WORKSPACE"])/"report"/paths(SELECT))
