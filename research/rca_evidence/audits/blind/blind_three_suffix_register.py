"""One approved phase 68 main suffix. Registration only, no model client."""
from blind_event_register import stage
from blind_three_main import MODEL, ORDER, ledger
from blind_three_suffix import COUNT, PAYLOADS, PID, inputs
from branch_ledger import REPO, SELECT, RESERVE, approval, batch_id, digest, need

LIMIT = 4_000_000


def documents(payloads, revision, encrypted_digest):
    slots = list(map(digest, payloads))
    need(len(slots) == len(set(slots)) == COUNT == 53 and digest(slots) == PAYLOADS,
         "Only the frozen suffix is authorized")
    study = digest(dict(schema=1, domain="fixed", payload_sha256=slots))
    authority = dict(owner=SELECT, authority="specific-owner-grant", study=study,
                     calls=COUNT, batch_cap=LIMIT, source_commit=revision, model=MODEL,
                     scope="2026-12-25 owner approved one phase 68 suffix of the phase 65 trial, positions 14-66. "
                           "At most 53 Qwen3.8-Flash calls in frozen order, serial, no retries. "
                           "4000000 ledger tokens including this batch's reservations. Keep position 13 open. No stress requests.",
                     input_plan=ORDER)
    grant = digest(authority)
    auth_id = digest(["owner-grant", grant])
    pid = batch_id(SELECT, auth_id, study)
    plan = dict(kind="fixed", plan_id=pid, study_id=study, input_plan=ORDER, phase=68,
                previous=PID, first_position=14, last_position=66,
                payload_digest=PAYLOADS, panel="main", serial=True, retries=0,
                timeout_seconds=300, temperature=0, max_tokens=16384)
    a = dict(owner=SELECT, repo=REPO, plan=pid, source_commit=revision, auth_id=auth_id,
             calls=COUNT, batch_cap=LIMIT, reserve=RESERVE, kind="fixed", model=MODEL,
             timeout=300, study_id=study, plan_document_sha256=digest(plan), slots=slots,
             encrypted_input_sha256=encrypted_digest, output_handling="encrypted-new-run-only")
    record = dict(approval_sha256=approval(a, SELECT, pid), auth_id=auth_id,
                  authority=authority["authority"], reviewed_authority_ref=grant,
                  calls=COUNT, batch_cap=LIMIT, source_commit=revision)
    return authority, plan, a, record


if __name__ == "__main__":
    _, _, balance = ledger()
    need(balance["open_new"] == RESERVE, "Expected exactly one outstanding reservation")
    stage(inputs, documents, 68)
