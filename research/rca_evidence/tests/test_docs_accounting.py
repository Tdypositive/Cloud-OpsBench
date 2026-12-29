"""Isolated branch-gate tests. No provider, credentials, dispatch or remote writes."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import branch_preflight as gate
from branch_ledger import (DOCS, SELECT, TARGET, REPO, CAP, RESERVE, DOCS_OPENING, Denied,
                           batch_id, digest, empty, fold, paths, binding)

ROOT = Path(__file__).resolve().parents[3]


class DocsAccounting(unittest.TestCase):
    def setUp(self):
        self.home = paths(DOCS)
        opening = json.loads((ROOT/self.home/"opening.json").read_bytes())
        self.assertEqual(digest(opening), DOCS_OPENING)
        self.base, self.head = "1"*40, "2"*40
        self.ref = "refs/heads/"+DOCS
        self.event = dict(before=self.base, after=self.head, ref=self.ref, forced=False, deleted=False)
        auth, study = digest("test authorization"), digest("test study")
        self.pid = batch_id(DOCS, auth, study)
        plan = dict(kind="native", plan_id=self.pid, study=dict(plan_id=study))
        self.a = dict(owner=DOCS, repo=REPO, plan=self.pid, source_commit=self.base, auth_id=auth,
                      calls=1, batch_cap=RESERVE, reserve=RESERVE, slots=[digest("slot")], kind="native",
                      model="qwen3.8-flash", timeout=180, study_id=study, plan_document_sha256=digest(plan),
                      output_handling="encrypted-new-run-only")
        self.record = dict(approval_sha256=digest(self.a), auth_id=auth, authority="specific-owner-grant",
                           reviewed_authority_ref=digest("test review"), calls=1, batch_cap=RESERVE,
                           source_commit=self.base)
        self.act = dict(branch=DOCS, mode="active", limits={"cumulative":30_000_000},
                        opening_sha256=DOCS_OPENING, peer_genesis_commit="3"*40, legacy_writer_retired=True,
                        authorized_plans={self.pid:self.record})
        self.doc = empty(DOCS, opening, DOCS_OPENING)
        self.files = {"activation.json":self.act, "journal.json":self.doc, "opening.json":opening,
                      f"approvals/{self.pid}.json":self.a, f"plans/{self.pid}.json":plan}

    def check_marker(self, mode="live", actor="150166460", attempt="1", extra=""):
        name = ("live" if mode == "live" else "preflight")+"-request.json"
        req = dict(schema=2, owner=DOCS, mode=mode, parent=self.base)
        if mode != "accounting-readback":
            req.update(plan=self.pid, approval_sha256=digest(self.a))

        def pinned(rev, path):
            self.assertTrue(path.startswith(self.home))
            if rev == self.head:
                self.assertEqual(path, self.home+name)
                return req
            self.assertEqual(rev, self.base)
            return self.files[path[len(self.home):]]

        def git(cmd, *args):
            if cmd == "rev-parse":
                return self.base.encode()
            if cmd == "diff":
                return (self.home+name+extra).encode()
            self.assertEqual((cmd, *args), ("merge-base", "--is-ancestor", self.base, self.base))
            return b""

        with patch.object(gate, "git", git), patch.object(gate, "pinned", pinned):
            return gate.preflight(REPO, self.ref, attempt, actor, self.head, self.event)

    def test_separate_binding(self):
        self.assertEqual(binding(REPO, self.ref, "1"), DOCS)
        self.assertEqual(len({paths(b) for b in (TARGET, SELECT, DOCS)}), 3)
        self.assertEqual([CAP[b] for b in (TARGET, SELECT, DOCS)], [30_000_000, None, 30_000_000])
        with self.assertRaises(Denied):
            binding(REPO, self.ref+"-copy", "1")
        with self.assertRaises(Denied):
            fold(dict(self.doc, owner=SELECT), self.files["opening.json"], DOCS, DOCS_OPENING)

    def test_readback_cannot_dispatch(self):
        self.act["authorized_plans"].clear()
        result = self.check_marker("accounting-readback")
        self.assertEqual((result["status"], result["provider_calls"], result["writes"],
                          result["registered_plans"]), ("accounting-readback-only", 0, 0, 0))
        for mode in ("live", "offline"):
            with self.assertRaises(Denied):
                self.check_marker(mode)

    def test_only_specific_reviewed_grant(self):
        self.assertEqual(self.check_marker("offline")["status"], "offline-preflight")
        self.assertEqual(self.check_marker()["status"], "approved-live")
        self.record["authority"] = "existing-standing-scope"
        for mode in ("live", "offline"):
            with self.assertRaises(Denied):
                self.check_marker(mode)

    def test_scope_and_release_marker(self):
        for changes in (dict(actor="0"), dict(attempt="2"), dict(extra="\nsecond-file")):
            with self.assertRaises(Denied):
                self.check_marker(**changes)
        self.act["limits"]["cumulative"] = None
        with self.assertRaises(Denied):
            self.check_marker()
        self.act["limits"]["cumulative"] = CAP[DOCS]
        self.a["owner"] = SELECT
        with self.assertRaises(Denied):
            self.check_marker()

    def test_cumulative_limit(self):
        count = CAP[DOCS] // RESERVE
        self.a.update(calls=count+1, batch_cap=CAP[DOCS]+RESERVE, slots=[digest("slot")]*(count+1))
        events = self.doc["events"]
        events.append(dict(kind="claim", plan=self.pid, run="1", approval=self.a))
        for i in range(count+1):
            events.append(dict(kind="reserve", plan=self.pid, run="1", index=i,
                               slot=self.a["slots"][i], request=digest(i)))
        with self.assertRaisesRegex(Denied, "branch cap"):
            fold(self.doc, self.files["opening.json"], DOCS, DOCS_OPENING)
        events.pop()
        result = fold(self.doc, self.files["opening.json"], DOCS, DOCS_OPENING)
        self.assertEqual(result["open_new"], count*RESERVE)

    def test_reuse_and_reservations(self):
        claim = dict(kind="claim", plan=self.pid, run="1", approval=self.a)
        self.doc["events"].append(claim)
        with self.assertRaises(Denied):
            self.check_marker()
        self.doc["events"].append(dict(kind="reserve", plan=self.pid, run="1", index=0,
                                       slot=self.a["slots"][0], request=digest("test")))
        result = fold(self.doc, self.files["opening.json"], DOCS, DOCS_OPENING)
        self.assertEqual(result["conservative_cap_occupancy"], RESERVE)
        self.doc["events"].append(self.doc["events"][-1])
        with self.assertRaises(Denied):
            fold(self.doc, self.files["opening.json"], DOCS, DOCS_OPENING)
