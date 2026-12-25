"""Phase 60: preserve all paired payloads; reverse each adjacent pair once."""
from pathlib import Path
import json

from blind_event_register import FROZEN, MODEL, LIMIT, inputs, stage
from blind_node_review import digest as prompt_id
from branch_ledger import REPO, SELECT, RESERVE, approval, batch_id, digest, need, paths

PREVIOUS = "7c440b8221a32a194e6a2becbfcd9224f26d2f4c8cd6399bc9c4ac5fdea0d6ef"
COUNT = 24


def reverse(panel, bank, payloads, slots):
    need(len(bank) == len(payloads) == len(slots) and
         [digest(p) for p in payloads] == slots, "Source requests drifted")
    rank = {k: i for i,(k,_) in enumerate(bank)}
    need(len(rank) == len(bank), "Repeated prompt in source")
    groups, seen = [], set()
    for row in panel:
        left, right = [rank[prompt_id(p)] for p in row["prompts"]]
        indices = {left,right}
        need(not (seen & indices), "Duplicate prefix")
        seen.update(indices)
        need((left == right) == (row["status"] == "no_pair"), "Control mismatch")
        if left != right:
            need(abs(left-right) == 1, "Source pair not adjacent")
            groups.append((min(indices), row))
    need(seen == set(range(len(bank))), "Unassigned source requests")
    groups.sort(key=lambda pair: pair[0])
    order = [i for start,_ in groups for i in (start+1,start)]
    return [row for _,row in groups], [bank[i] for i in order], [payloads[i] for i in order]


def repeated(archive):
    home = Path(paths(SELECT))
    prior = json.loads((home/"approvals"/(PREVIOUS+".json")).read_bytes())
    rows, bank, payloads = reverse(*inputs(archive), prior["slots"])
    need(len(rows)==12 and len({tuple(r["case"]) for r in rows})==7
         and len(bank)==len(payloads)==COUNT, "Not the complete paired panel")
    return rows, bank, payloads


def documents(payloads, revision, encrypted_digest):
    slots = [digest(item) for item in payloads]
    need(len(slots) == len(set(slots)) == COUNT, "Invalid payload count")
    study = digest(dict(schema=1, domain="fixed", payload_sha256=slots))
    authority = dict(owner=SELECT, authority="specific-owner-grant", study=study,
                     calls=COUNT, batch_cap=LIMIT, source_commit=revision, model=MODEL,
                     scope="2026-12-25 owner approved one phase 60 reverse-order replication of phase 59. "
                           "At most 24 requests and 3000000 ledger tokens. Serial. No retries.",
                     input_plan=FROZEN)
    grant = digest(authority)
    auth_id = digest(["owner-grant", grant])
    pid = batch_id(SELECT, auth_id, study)
    plan = dict(kind="fixed", plan_id=pid, study_id=study, input_plan=FROZEN, phase=60, previous=PREVIOUS, order="swap-adjacent-pairs-exclude-controls",
                serial=True, retries=0, timeout_seconds=300, temperature=0, max_tokens=16384)
    a = dict(owner=SELECT, repo=REPO, plan=pid, source_commit=revision, auth_id=auth_id,
             calls=COUNT, batch_cap=LIMIT, reserve=RESERVE, kind="fixed", model=MODEL,
             timeout=300, study_id=study, plan_document_sha256=digest(plan), slots=slots,
             encrypted_input_sha256=encrypted_digest, output_handling="encrypted-new-run-only")
    reg = dict(approval_sha256=approval(a, SELECT, pid), auth_id=auth_id,
               authority=authority["authority"], reviewed_authority_ref=grant,
               calls=COUNT, batch_cap=LIMIT, source_commit=revision)
    return authority, plan, a, reg


if __name__ == "__main__":
    stage(repeated, documents, 60)
