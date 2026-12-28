"""Phase 101.4 only. Registration has no provider call or journal mutation."""
from branch_ledger import REPO as REPOSITORY, SELECT, RESERVE, approval, batch_id, digest, need
from blind_event_register import stage as seal
from gap_panel101 import inputs, fingerprint, MODEL, FROZEN, COUNT, LIMIT


def documents(payloads,revision,encrypted_digest):
    study=fingerprint(payloads)
    slots=list(map(digest,payloads))
    need(study==FROZEN and len(slots)==len(set(slots))==COUNT,"Unexpected study")
    authority=dict(owner=SELECT,authority="specific-owner-grant",study=study,
        calls=COUNT,batch_cap=LIMIT,source_commit=revision,model=MODEL,
        scope="2026-12-28 phase 101.4 first batch only. Ten exposed fixed prefixes. v3 vs rationale only. "
              "Two planned A/B rounds with unique client request IDs, including silent controls. "
              "40 serial next decisions maximum, no retries, 2000000 tokens including reservations. "
              "At most one local snapshot read per decision. No phase 101.5.")
    grant=digest(authority)
    auth_id=digest(["owner-grant",grant])
    pid=batch_id(SELECT,auth_id,study)
    plan=dict(kind="fixed",plan_id=pid,study_id=study,phase="101.4",order="gap-101-order/crossover",
              serial=True,retries=0,timeout_seconds=300,temperature=0,max_tokens=4096)
    a=dict(owner=SELECT,repo=REPOSITORY,plan=pid,source_commit=revision,auth_id=auth_id,
           calls=COUNT,batch_cap=LIMIT,reserve=RESERVE,kind="fixed",model=MODEL,
           timeout=300,study_id=study,plan_document_sha256=digest(plan),slots=slots,
           encrypted_input_sha256=encrypted_digest,output_handling="encrypted-new-run-only")
    reg=dict(approval_sha256=approval(a,SELECT,pid),auth_id=auth_id,
             authority=authority["authority"],reviewed_authority_ref=grant,
             calls=COUNT,batch_cap=LIMIT,source_commit=revision)
    return authority,plan,a,reg


if __name__=="__main__":
    seal(inputs,documents,"101.4")
