"""Register one new v2 fixed batch. Only immutable prompt views enter the package.
Offline: no model client, submission marker, journal write, or plaintext in git.
"""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import copy
import json
import os
import subprocess

import overnight_budget as budget
from branch_execution import execute_guarded
from branch_ledger import (REPO, SELECT, RESERVE, approval, batch_id, canonical, digest,
                           fold, need, paths)
from blind_event_preview import materialize

FROZEN = "cac5c21909b03ce6da25bfe85e1d3b8c272d6c76e6848a21248209198869cff3"
COUNT = 28
LIMIT = 3_000_000
MODEL = "qwen3.8-flash"


def inputs(archive):
    from blind_factor_batch import restore_plan
    from reconcile_blind import extract
    with TemporaryDirectory() as folder:
        extract(archive, Path(folder))
        rows, _, _ = restore_plan(Path(folder))
    panel, bank, summary = materialize(rows)
    need(summary["plan"] == FROZEN and len(bank) == COUNT and summary["prompt_bytes"] == 296436,
         "Frozen input mismatch")
    payloads = [dict(model=MODEL, messages=[dict(role="user", content=prompt)],
                     temperature=0, max_tokens=16384, response_format=dict(type="json_object"))
                for _, prompt in bank]
    return panel, bank, payloads


def documents(payloads, revision, encrypted_digest):
    slots = [digest(item) for item in payloads]
    need(len(slots) == len(set(slots)) == COUNT, "Invalid payload count")
    study = digest(dict(schema=1, domain="fixed", payload_sha256=slots))
    authority = dict(owner=SELECT, authority="specific-owner-grant", study=study,
                     calls=COUNT, batch_cap=LIMIT, source_commit=revision, model=MODEL,
                     scope="2026-12-25 owner approved one phase 59 two-view development batch. "
                           "At most 28 requests and 3000000 ledger tokens. Serial. No retries.",
                     input_plan=FROZEN)
    grant = digest(authority)
    auth_id = digest(["owner-grant", grant])
    pid = batch_id(SELECT, auth_id, study)
    plan = dict(kind="fixed", plan_id=pid, study_id=study, input_plan=FROZEN, phase=59,
                serial=True, retries=0, timeout_seconds=300, temperature=0, max_tokens=16384)
    a = dict(owner=SELECT, repo=REPO, plan=pid, source_commit=revision, auth_id=auth_id,
             calls=COUNT, batch_cap=LIMIT, reserve=RESERVE, kind="fixed", model=MODEL,
             timeout=300, study_id=study, plan_document_sha256=digest(plan), slots=slots,
             encrypted_input_sha256=encrypted_digest, output_handling="encrypted-new-run-only")
    reg = dict(approval_sha256=approval(a, SELECT, pid), auth_id=auth_id,
               authority=authority["authority"], reviewed_authority_ref=grant,
               calls=COUNT, batch_cap=LIMIT, source_commit=revision)
    return authority, plan, a, reg


def simulate(doc, cut, act, a, plan, payloads, fail_at=None):
    """Run the actual guard in memory with the real branch opening and fake usage."""
    home = paths(SELECT)
    before = fold(doc, cut, SELECT, act["opening_sha256"])
    config = {home + "activation.json": act, home + "opening.json": cut,
              home + "approvals/" + a["plan"] + ".json": a}

    class Memory:
        def __init__(self):
            self.versions = {"0"*40: copy.deepcopy(doc)}
            self.head = "0"*40

        def read_config_at(self, branch, head, path):
            return config[path]

        def read_at(self, branch, head, path):
            return self.versions[head]

        def commit(self, branch, head, path, data):
            need(self.head == head and branch == SELECT and path == home+"journal.json", "CAS")
            self.head = f"{len(self.versions):040x}"
            self.versions[self.head] = copy.deepcopy(data)
            return self.head

    store = Memory()
    sent = []

    class Fake:
        _client = NS(max_retries=0, _client=NS(follow_redirects=False))

        def create(self, **payload):
            last = store.versions[store.head]["events"][-1]
            need(last["kind"] == "reserve" and last["index"] == len(sent)
                 and last["request"] == digest(payload), "Unreserved simulated send")
            sent.append(digest(payload))
            if len(sent) == fail_at:
                raise TimeoutError("simulated")
            usage = dict(prompt_tokens=100, completion_tokens=100, total_tokens=200,
                         completion_tokens_details=dict(reasoning_tokens=50))
            return NS(id="simulation-"+str(len(sent)), model=MODEL, usage=usage,
                      model_dump_json=lambda: "{}")

    sdk = NS(base_url=budget.ENDPOINT, max_retries=0, _client=NS(follow_redirects=False),
             chat=NS(completions=Fake()))
    env = dict(GITHUB_REPOSITORY=REPO, GITHUB_REF="refs/heads/"+SELECT,
               GITHUB_RUN_ATTEMPT="1", GITHUB_RUN_ID="590000000000001", GITHUB_ACTOR_ID="150166460")
    with TemporaryDirectory() as tmp:
        try:
            execute_guarded(store=store, env=env, at=store.head, approved_digest=digest(a),
                            code=None, revision=a["source_commit"], plan=plan, output=tmp,
                            budget=budget, sdk=sdk, payloads=payloads)
        except TimeoutError:
            if fail_at is None:
                raise
    after = fold(store.versions[store.head], cut, SELECT, act["opening_sha256"])
    expected = fail_at or len(payloads)
    held = RESERVE if fail_at else 0
    need(sent == a["slots"][:expected] and after["open_new"]-before["open_new"] == held
         and after["new_debit"]-before["new_debit"] == held + (expected-int(bool(fail_at)))*250,
         "Unexpected simulated reservation, dispatch or settlement")
    print("SIM59", len(sent), "sends", held, "held in memory only")


def register():
    stage(inputs, documents, 59)


def stage(builder, make_documents, phase):
    tmp = Path(os.environ["RUNNER_TEMP"])
    revision = os.environ["GITHUB_SHA"]
    need(os.environ["GITHUB_REF"] == "refs/heads/"+SELECT and os.environ["GITHUB_RUN_ATTEMPT"] == "1"
         and subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() == revision,
         "Wrong staging context")
    password = os.environ.pop("PASS").encode() + b"\n"
    _, _, payloads = builder(tmp/"saved.tar.gz")
    raw = canonical(dict(schema="new-v2-fixed-input", owner=SELECT, payloads=payloads))
    plain, sealed = tmp/"new-views.json", tmp/"new-views.gpg"
    plain.write_bytes(raw)
    gpg = ["gpg", "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase-fd", "0"]
    try:
        subprocess.run(gpg+["--symmetric", "--cipher-algo", "AES256", "-o", str(sealed), str(plain)],
                       input=password, check=True)
        recovered = subprocess.check_output(gpg+["--decrypt", str(sealed)], input=password)
        need(recovered == raw, "Encrypted input verification failed")
    finally:
        plain.unlink(missing_ok=True)
    authority, plan, a, reg = make_documents(payloads, revision, sha256(sealed.read_bytes()).hexdigest())
    home = Path(paths(SELECT))
    act, cut, doc = [json.loads((home/(name+".json")).read_bytes())
                     for name in ("activation", "opening", "journal")]
    pid = a["plan"]
    need(act["legacy_writer_retired"] and pid not in act["authorized_plans"]
         and not any(e["kind"] == "claim" and e["approval"]["study_id"] == a["study_id"]
                     for e in doc["events"]), "Prior claim or registration")
    act["authorized_plans"][pid] = reg
    simulate(doc, cut, act, a, plan, payloads)
    simulate(doc, cut, act, a, plan, payloads, fail_at=2)
    for part, key, value in (("authority", digest(authority), canonical(authority)),
                             ("approvals", pid, canonical(a)), ("plans", pid, canonical(plan)),
                             ("inputs", pid, sealed.read_bytes())):
        dest = home/part/(key + (".gpg" if part == "inputs" else ".json"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as output:
            output.write(value)
    (home/"activation.json").write_bytes(canonical(act))
    print("REGISTER"+str(phase), pid, digest(a), len(payloads), a["batch_cap"])


if __name__ == "__main__":
    register()
