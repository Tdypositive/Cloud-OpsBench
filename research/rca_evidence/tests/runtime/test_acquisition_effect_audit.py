"""Independent transition tests; no benchmark labels or model requests."""
import unittest
from types import SimpleNamespace
from asrs_decision import Candidate, Finding
from acquisition_effect_audit import snapshot, difference, audit_receipts

def finding(ref=None, negative=False, conflict=False):
    if ref is None:
        return Finding()
    return Finding(source_conflicts=frozenset({ref})) if conflict else (
        Finding(negative=frozenset({ref})) if negative else Finding(positive=frozenset({ref})))

def candidate(name, m=None, l=None, x=None):
    return Candidate(name, "snapshot", finding(1), m or finding(), l or finding(), x or finding())

def state(*candidates, readiness=None):
    return snapshot([(c, {"competition_scope_key": "shared", "semantic_review_readiness": {"status": readiness}})
                     for c in candidates])

class EffectTests(unittest.TestCase):
    def test_unknown_resolution_is_receipt_bound(self):
        a = state(candidate("a"))
        b = state(candidate("a", finding(-1)))
        result = difference(a, b, -1)
        self.assertEqual(result["receipt_bound_unknown_resolutions"], 1)
        self.assertEqual(difference(a, b, -2)["receipt_bound_unknown_resolutions"], 0)

    def test_source_readiness_is_not_causal_progress(self):
        c = candidate("a")
        result = difference(state(c, readiness="missing"), state(c, readiness="ready"), -1)
        self.assertTrue(result["tracked_state_changed"])
        self.assertFalse(result["receipt_bound_verdict_or_competition_progress"])

    def test_code_readiness_is_tracked_separately(self):
        c = candidate("a")
        before = snapshot([(c, {"code_review_readiness": "missing"})])
        after = snapshot([(c, {"code_review_readiness": "ready"})])
        result = difference(before, after, -1)
        self.assertEqual(result["semantic_readiness_changes"], 1)
        self.assertFalse(result["receipt_bound_verdict_or_competition_progress"])

    def test_displayed_source_progress_without_candidate(self):
        import json
        from evidence_ledger import EvidenceLedger
        from independent_evidence import observation_rows
        for app in ("one", "renamed"):
            ledger = EvidenceLedger("demo")
            entries = [
                ("ListCodeFiles", {"app_name": app}, json.dumps({"service": app,
                    "root": "code/" + app, "files": [{"path": "a.py"}, {"path": "b.py"}]})),
                ("GetSourceCode", {"app_name": app, "file_path": "a.py"}, "a = 1"),
                ("GetSourceCode", {"app_name": app, "file_path": "b.py"}, "b = 2"),
            ]
            for i, (tool, args, raw) in enumerate(entries, 1):
                ledger.append(SimpleNamespace(step_id=-i, action_name=tool, action_input=args,
                    observation=raw, error=None))
            advice = [{"status":"read","read":{"status":"read","receipt": e,
                       "action":{"tool":e["tool"],"arguments":e["args"]}}} for e in ledger.entries]
            report = audit_receipts(EvidenceLedger("demo"), observation_rows(ledger),
                                    ledger.entries, advice, lambda _: [])
            self.assertEqual(report["usable_reads_with_source_input_progress"], 3)
            self.assertEqual(report["displayed_source_batches_completed"], 1)
            self.assertEqual(report["new_displayed_files"], 2)
            self.assertEqual(report["usable_reads_with_receipt_bound_progress"], 0)
            self.assertEqual(report["usable_reads_with_tracked_change"], 0)

    def test_candidate_discovery_not_proof(self):
        result = difference(state(), state(candidate("a", finding(-1))), -1)
        self.assertEqual(result["new_candidates"], 1)
        self.assertFalse(result["receipt_bound_verdict_or_competition_progress"])

    def test_conflict_not_unknown_resolution(self):
        result = difference(state(candidate("a")), state(candidate("a", finding(-1, conflict=True))), -1)
        self.assertEqual(result["receipt_bound_conflicts_discovered"], 1)
        self.assertEqual(result["receipt_bound_unknown_resolutions"], 0)

    def test_same_effect_rival_refutation(self):
        lead = candidate("a", finding(1), finding(1))
        rival = candidate("b", finding(1))
        result = difference(state(lead, rival), state(lead, candidate("b", finding(-1, negative=True))), -1)
        self.assertEqual(result["receipt_bound_competition_progress"], 1)
        self.assertEqual(difference(state(lead, rival), state(lead), -1)["receipt_bound_competition_progress"], 0)

    def test_no_change_not_a_refutation(self):
        c = state(candidate("a", finding(1)))
        self.assertFalse(difference(c, c, -1)["tracked_state_changed"])

    def test_rename_invariance(self):
        def run(name):
            return difference(state(candidate(name)), state(candidate(name, finding(-1))), -1)
        self.assertEqual(run("app/one"), run("app/two"))

    def test_archive_ownership_and_prefix(self):
        from evidence_ledger import EvidenceLedger
        from independent_evidence import observation_rows
        ledger = EvidenceLedger("demo")
        for ref in (1, -1, -2):
            ledger.append(SimpleNamespace(step_id=ref, action_name="GetAlerts", action_input={},
                observation="captured observation " + str(ref), error=None))
        entry = ledger.entries[1]
        advice = [{"status": "read", "read": {"status": "read", "receipt": entry,
                   "action": {"tool": entry["tool"], "arguments": entry["args"]}}}]
        prefixes = []
        def evaluate(current):
            prefixes.append([e["step"] for e in current.entries])
            return []
        rows = observation_rows(ledger)
        report = audit_receipts(EvidenceLedger("demo"), rows, ledger.entries, advice, evaluate)
        self.assertEqual(prefixes, [[1], [1, -1]])
        self.assertEqual(report["cdea_read_attempts"], 1)
        self.assertEqual(report["reads"][0]["ref"], -1)
        self.assertEqual(report["live_model_requests"], 0)
        rows[1]["observation"] += " tampered"
        with self.assertRaises(ValueError):
            audit_receipts(EvidenceLedger("demo"), rows, ledger.entries, advice, evaluate)
        with self.assertRaises(ValueError):
            audit_receipts(EvidenceLedger("demo"), rows[:1], ledger.entries[:1], advice, evaluate)

if __name__ == "__main__":
    unittest.main()
