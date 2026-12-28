import unittest
from asrs_decision import Finding, Verdict
from asrs_competitors import exclusion, quota_exclusion


def yes(*refs):
    return Finding(frozenset(refs))


def no(*refs):
    return Finding(negative=frozenset(refs))


class ExclusionTest(unittest.TestCase):
    def test_missing_is_not_refutation(self):
        self.assertEqual(exclusion(["a", "b"], {"a": no(1)}, coverage_refs={9}).verdict, Verdict.UNKNOWN)

    def test_open_universe_cannot_support(self):
        self.assertEqual(exclusion(["a"], {"a": no(1)}).verdict, Verdict.UNKNOWN)

    def test_complete_independent_refutations(self):
        self.assertEqual(exclusion(["a", "b"], {"a": no(1), "b": no(2)}, coverage_refs={9}), yes(1, 2, 9))

    def test_supported_rival_refutes_exclusion(self):
        self.assertEqual(exclusion(["a", "b"], {"a": yes(3)}), no(3))

    def test_conflicting_proofs_are_retained(self):
        finding = exclusion(["a"], {"a": Finding(frozenset({2}), frozenset({1}))}, coverage_refs={9})
        self.assertEqual(finding.verdict, Verdict.CONFLICT)
        self.assertEqual(finding.positive, {1, 9})
        self.assertEqual(finding.negative, {2})

    def test_conflicted_source_cannot_certify_exclusion(self):
        row = Finding(negative=frozenset({1}), source_conflicts=frozenset({2, 3}))
        result = exclusion(["a"], {"a": row}, coverage_refs={9})
        self.assertEqual(result.verdict, Verdict.CONFLICT)
        self.assertFalse(result.positive)
        self.assertEqual(result.source_conflicts, {2, 3})

    def test_conflicted_binding_cannot_certify_rival(self):
        binding = Finding(positive=frozenset({1}), source_conflicts=frozenset({4, 5}))
        finding, rivals = quota_exclusion(binding, yes(2), ["cpu"], frozenset({3}))
        self.assertEqual(finding.verdict, Verdict.UNKNOWN)
        self.assertEqual(rivals["namespace_cpu_quota_exceeded"].verdict, Verdict.UNKNOWN)

    def test_empty_universe_needs_coverage(self):
        self.assertEqual(exclusion([], {}).verdict, Verdict.UNKNOWN)
        self.assertEqual(exclusion([], {}, coverage_refs={9}), yes(9))

    def test_unexpected_identity_rejected(self):
        with self.assertRaises(ValueError):
            exclusion(["a"], {"b": yes(1)})

    def test_quota_rivals_without_evidence_are_unknown(self):
        finding, rivals = quota_exclusion(yes(1), yes(2), [], frozenset({3}))
        self.assertEqual(finding.verdict, Verdict.UNKNOWN)
        self.assertEqual(len(rivals), 3)
        self.assertTrue(all(r.verdict == Verdict.UNKNOWN for r in rivals.values()))

    def test_same_attempt_cpu_and_memory_and_other(self):
        finding, rivals = quota_exclusion(yes(1), yes(2), ["requests.cpu", "limits.cpu", "memory", "requests.storage"], frozenset({3}))
        self.assertEqual(finding, no(1, 2, 3))
        self.assertEqual(rivals["namespace_cpu_quota_exceeded"], yes(1, 2, 3))
        self.assertEqual(rivals["namespace_memory_quota_exceeded"], yes(1, 2, 3))
        self.assertEqual(rivals["quota_dimension:requests.storage"].verdict, Verdict.UNKNOWN)
        self.assertEqual(rivals["missing_service_account"].verdict, Verdict.UNKNOWN)

    def test_unbound_or_refuted_link_cannot_support_rival(self):
        for binding, link in [(Finding(), yes(2)), (yes(1), no(2)), (yes(1), Finding(frozenset({2}), frozenset({4})))]:
            finding, _ = quota_exclusion(binding, link, ["cpu"], frozenset({3}))
            self.assertEqual(finding.verdict, Verdict.UNKNOWN)

    def test_unmapped_dimension_is_not_a_verified_rival(self):
        finding, rivals = quota_exclusion(yes(1), yes(2), ["requests.storage"], frozenset({3}))
        self.assertEqual(finding.verdict, Verdict.UNKNOWN)
        self.assertEqual(rivals["quota_dimension:requests.storage"].verdict, Verdict.UNKNOWN)

    def test_missing_mechanism_refs_cannot_support_rival(self):
        finding, _ = quota_exclusion(yes(1), yes(2), ["cpu"], frozenset())
        self.assertEqual(finding.verdict, Verdict.UNKNOWN)


if __name__ == "__main__":
    unittest.main()
