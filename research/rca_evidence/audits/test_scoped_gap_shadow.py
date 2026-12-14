"""Secret-free regression of the detached scoped-gap shadow."""
import unittest

from scoped_gap_shadow import (
    Blocker, Capability, Check, Evidence, Frame, Gap, Phase, Receipt, Signal, reduce_gap,
)


def token(n):
    return f"{n:064x}"


NETWORK = ("network_comparison", "window-a", "frontend", "checkout", "network")
DIRECT_GAPS = ("path_scoped_network_delay", "path_scoped_packet_loss_rate", "executed_request_path")
KEY = Gap(NETWORK, DIRECT_GAPS[0])


def observed(gap=KEY, ref=-3, meaning=token(9), status="observed",
             signal=Signal.DIRECT, verified=True, basis=None):
    return Receipt(gap, ref, (ref,) if basis is None else basis, status, meaning, signal, verified)


def cap(gap=KEY, contract=token(1), registered=True, verified=True):
    return Capability(gap, contract, registered, verified)


def checker(gap=KEY, contract=token(1), basis=(-2,),
            outcomes=(("high", "favor-a"), ("normal", "favor-b"), ("indeterminate", "neither")),
            verified=True, blocker=None):
    return Check(gap, contract, basis, outcomes, verified, blocker)


def frame(gap=KEY, visible=(-2, -3), stalled=True, caps=(), checks=(), receipts=(),
          ledger=token(50), complete=True):
    return Frame(ledger, gap, frozenset(visible), stalled, complete, caps, checks, receipts)


class StateTransitions(unittest.TestCase):
    def test_four_phases_are_distinct_and_never_dispatch(self):
        absent = reduce_gap(None, frame())
        self.assertEqual(absent.phase, Phase.NO_VALIDATED_CAPABILITY)
        known = reduce_gap(absent.state, frame(caps=(cap(),)))
        self.assertEqual(known.phase, Phase.NO_CURRENT_OFFER)
        blocked = reduce_gap(known.state, frame(caps=(cap(),),
                             checks=(checker(blocker=Blocker.DEPENDENCY),)))
        self.assertEqual(blocked.phase, Phase.BLOCKED)
        self.assertEqual(blocked.blocked_reasons, (Blocker.DEPENDENCY.value,))
        ready = reduce_gap(blocked.state, frame(caps=(cap(),), checks=(checker(),)))
        self.assertEqual(ready.phase, Phase.TESTABLE)
        self.assertIsNone(ready.advisory)
        self.assertEqual(known.state.revision, blocked.state.revision)
        self.assertEqual(blocked.state.revision, ready.state.revision)
        self.assertTrue(all(v.advisory_only and v.state.evidence == Evidence.UNKNOWN
                            for v in (absent, known, blocked, ready)))
        for name in ("action", "submit", "rank", "accepted", "fault_cause"):
            self.assertFalse(hasattr(ready, name))

    def test_listed_unverified_or_foreign_capability_can_never_reopen(self):
        foreign = Gap(("network_comparison", "window-b", "frontend", "checkout", "network"),
                      DIRECT_GAPS[0])
        old = reduce_gap(None, frame())
        for c in (cap(verified=False), cap(registered=False), cap(gap=foreign), cap(contract="ListedTool")):
            with self.subTest(c=c):
                v = reduce_gap(old.state, frame(caps=(c,), checks=(checker(),)))
                self.assertEqual(v.phase, Phase.NO_VALIDATED_CAPABILITY)
                self.assertEqual(v.state.revision, old.state.revision)
                self.assertIsNone(v.advisory)

    def test_check_needs_proven_discrimination_and_all_visible_anchors(self):
        for ch in (checker(verified=False), checker(basis=()), checker(basis=(True,)),
                   checker(basis=(-99,)), checker(contract=token(2)),
                   checker(outcomes=(("hit", "context"), ("miss", "context"))),
                   checker(outcomes=(("same", "a"), ("same", "b"))),
                   checker(outcomes=(("one", "effect"),)), checker(blocker="some budget")):
            with self.subTest(ch=ch):
                v = reduce_gap(None, frame(caps=(cap(),), checks=(ch,)))
                self.assertEqual(v.phase, Phase.NO_CURRENT_OFFER)
                self.assertFalse(v.blocked_reasons)

    def test_ready_alternative_does_not_erase_an_independent_blocker(self):
        v = reduce_gap(None, frame(caps=(cap(), cap(contract=token(2))),
                checks=(checker(blocker=Blocker.ACCESS), checker(contract=token(2)))))
        self.assertEqual(v.phase, Phase.TESTABLE)
        self.assertEqual(v.blocked_reasons, (Blocker.ACCESS.value,))

    def test_no_stale_offer_when_a_previous_contract_is_not_current(self):
        a = reduce_gap(None, frame(caps=(cap(),), checks=(checker(),)))
        b = reduce_gap(a.state, frame(checks=(checker(),), complete=False))
        self.assertEqual(b.phase, Phase.CAPABILITY_VIEW_INCOMPLETE)
        self.assertEqual(b.state.revision, a.state.revision)
        self.assertEqual(b.state.active_contracts, a.state.active_contracts)
        self.assertEqual(b.state.evidence, Evidence.UNKNOWN)

    def test_ready_withdrawn_and_restored_newly_rearms_only_its_gap(self):
        ready = reduce_gap(None, frame(caps=(cap(),), checks=(checker(),)))
        # A verified complete current view plus verified removal, unlike
        # silence in an incomplete view, may withdraw active capability.
        missing = reduce_gap(ready.state, frame(caps=(cap(registered=False),), checks=(checker(),)))
        self.assertEqual(missing.phase, Phase.NO_VALIDATED_CAPABILITY)
        self.assertFalse(missing.state.active_contracts)
        self.assertEqual(missing.state.known_contracts, ready.state.known_contracts)
        self.assertEqual(missing.state.revision, ready.state.revision+1)
        restored = reduce_gap(missing.state, frame(caps=(cap(),), checks=(checker(),)))
        self.assertEqual(restored.phase, Phase.TESTABLE)
        self.assertEqual(restored.state.revision, missing.state.revision+1)
        self.assertEqual(restored.state.evidence, Evidence.UNKNOWN)
        with self.assertRaises(ValueError):
            reduce_gap(None, frame(caps=(cap(), cap(registered=False))))

    def test_blocked_and_unknown_each_have_one_notice_per_revision(self):
        old = reduce_gap(None, frame(caps=(cap(),)))
        b = reduce_gap(old.state, frame(caps=(cap(),), checks=(checker(blocker=Blocker.ACCESS),)))
        self.assertNotEqual(b.advisory, old.advisory)
        c = reduce_gap(b.state, frame(caps=(cap(),)))
        self.assertEqual(c.phase, Phase.NO_CURRENT_OFFER)
        self.assertIsNone(c.advisory)
        self.assertEqual(b.state.revision, c.state.revision)

    def test_nonstalled_request_does_not_preconsume_notice(self):
        old = reduce_gap(None, frame(stalled=False))
        self.assertIsNone(old.advisory)
        self.assertFalse(old.stalled)
        v=reduce_gap(old.state, frame())
        self.assertTrue(v.stalled)
        self.assertIsNotNone(v.advisory)

    def test_valid_receipt_reopens_only_once_for_semantically_new_identity(self):
        old = reduce_gap(None, frame())
        v = reduce_gap(old.state, frame(receipts=(observed(),)))
        self.assertEqual(v.novel_refs, (-3,))
        self.assertEqual(v.state.evidence, Evidence.INDEPENDENT_INPUT)
        self.assertEqual(v.state.revision, old.state.revision+1)
        self.assertEqual(v.advisory, "review_verified_scoped_input_without_promoting")
        n = reduce_gap(v.state, frame(visible=(-2, -3, 7),
                                     receipts=(observed(ref=7), observed())))
        self.assertEqual(n.novel_refs, ())
        self.assertEqual(n.state.revision, v.state.revision)
        self.assertIsNone(n.advisory)

    def test_raw_context_no_result_absence_or_fabricated_receipt_never_reopen(self):
        old = reduce_gap(None, frame())
        for item in (observed(status="unavailable"), observed(status="reused"), observed(status="failed"),
                     observed(signal=Signal.CONTEXT), observed(ref=-100), observed(ref=True),
                     observed(verified=False), observed(meaning="not canonical")):
            with self.subTest(item=item):
                v = reduce_gap(old.state, frame(receipts=(item,)))
                self.assertEqual(v.state, old.state)
                self.assertFalse(v.novel_refs)
                self.assertIsNone(v.advisory)

    def test_foreign_window_service_dimension_and_predicate_never_reopen(self):
        old = reduce_gap(None, frame())
        for field in range(5):
            q = list(NETWORK)
            q[field] += "-different"
            foreign = Gap(tuple(q), DIRECT_GAPS[0])
            with self.subTest(field=field):
                v = reduce_gap(old.state, frame(receipts=(observed(gap=foreign),)))
                self.assertEqual(v.state, old.state)
                with self.assertRaises(ValueError):
                    reduce_gap(old.state, frame(gap=foreign))
        other = Gap(NETWORK, DIRECT_GAPS[1])
        self.assertEqual(reduce_gap(old.state, frame(receipts=(observed(gap=other),))).state, old.state)

    def test_full_premise_receipt_basis_must_be_visible_before_acquisition(self):
        item=observed(ref=-4,basis=(-4,-3,-2,-1,4))
        before=reduce_gap(None, frame(visible=(-1,-2,-3,4),receipts=(item,)))
        self.assertFalse(before.novel_refs)
        hidden=reduce_gap(before.state, frame(visible=(-4,-3,-2,4),receipts=(item,)))
        self.assertEqual(hidden.state, before.state)
        good=reduce_gap(before.state, frame(visible=(-4,-3,-2,-1,4),receipts=(item,)))
        self.assertEqual(good.novel_refs, (-4,))
        self.assertEqual(good.state.evidence, Evidence.INDEPENDENT_INPUT)
        not_owned=observed(ref=-4,basis=(-3,-2,-1,4))
        self.assertFalse(reduce_gap(before.state, frame(visible=(-4,-3,-2,-1,4),receipts=(not_owned,))).novel_refs)

    def test_identical_question_from_different_diagnosis_cannot_reuse_state(self):
        old=reduce_gap(None, frame(ledger=token(50),receipts=(observed(),)))
        with self.assertRaises(ValueError):
            reduce_gap(old.state,frame(ledger=token(51),receipts=(observed(),)))
        self.assertEqual(reduce_gap(None,frame(ledger=token(51))).state.evidence,Evidence.UNKNOWN)

    def test_duplicate_reference_different_comparison_content_is_rejected(self):
        old = reduce_gap(None, frame(receipts=(observed(),)))
        with self.assertRaises(ValueError):
            reduce_gap(old.state, frame(receipts=(observed(meaning=token(31)),)))
        with self.assertRaises(ValueError):
            reduce_gap(None, frame(receipts=(observed(), observed(meaning=token(31)))))

    def test_verified_conflict_is_not_a_stop_or_a_positive_verdict(self):
        a = reduce_gap(None, frame(receipts=(observed(signal=Signal.CONFLICT),)))
        self.assertEqual(a.state.evidence, Evidence.CONFLICT)
        self.assertEqual(a.advisory, "review_conflicting_scoped_receipts")
        b = reduce_gap(a.state, frame(visible=(-2, -3, 8), receipts=(observed(ref=8),),
                                     caps=(cap(),), checks=(checker(),)))
        self.assertEqual(b.phase, Phase.TESTABLE)
        self.assertEqual(b.state.evidence, Evidence.CONFLICT)
        self.assertIsNone(b.advisory)
        self.assertTrue(b.advisory_only)
        new=reduce_gap(b.state, frame(visible=(-2,-3,8,9),
                    receipts=(observed(ref=9,meaning=token(22),signal=Signal.CONFLICT),)))
        self.assertEqual(new.advisory, "review_conflicting_scoped_receipts")
        self.assertIsNone(reduce_gap(new.state,frame()).advisory)

    def test_independent_new_capability_and_unchanged_evidence(self):
        a = reduce_gap(None, frame())
        b = reduce_gap(a.state, frame(caps=(cap(),), checks=(checker(),)))
        self.assertEqual(b.phase, Phase.TESTABLE)
        self.assertEqual(b.state.evidence, Evidence.UNKNOWN)
        self.assertEqual(b.novel_refs, ())
        self.assertEqual(b.state.revision, a.state.revision+1)
        self.assertEqual(reduce_gap(b.state, frame(caps=(cap(),), checks=(checker(),))).state, b.state)

    def test_input_order_does_not_change_result(self):
        values = (observed(ref=-3), observed(ref=7), observed(ref=8, meaning=token(11)))
        one = reduce_gap(None, frame(visible=(-2, -3, 7, 8), receipts=values))
        two = reduce_gap(None, frame(visible=(-2, -3, 7, 8), receipts=values[::-1]))
        self.assertEqual(one, two)

    def test_scope_or_visibility_cannot_be_deducted_from_malformed_input(self):
        for q in ((None,)*5, ("x",)*4, ("x", " ", None, None, None)):
            with self.subTest(q=q):
                with self.assertRaises(ValueError):
                    Gap(q, "predicate")
        with self.assertRaises(ValueError):
            reduce_gap(None, frame(visible=(-2, False)))


class ReadbackDerivedScenarios(unittest.TestCase):
    """Fixture-level checks from sanitized summaries, not a native replay."""

    def test_performance24_keeps_all_three_gaps_unknown_through_final_draft(self):
        gaps = tuple(Gap(NETWORK, cause) for cause in DIRECT_GAPS)
        state = {g: None for g in gaps}
        advisories = {g: 0 for g in gaps}
        # The sealed #8–18 stall audit observed invalid action, unavailable
        # returns, unrelated context outputs, extra source coverage and a
        # B-only update. None was a same-path M/L comparison. #19 submitted
        # through native code; this shadow does not intercept that action.
        from_trace = (("invalid",), ("unavailable",), ("context",), ("context",),
                      ("unavailable",), ("context",), ("unavailable",),
                      ("source_coverage",), ("source_coverage",), ("source_coverage",), ("B_only",))
        self.assertEqual(len(from_trace), 11)
        for g in gaps:
            initial=reduce_gap(None,frame(gap=g,visible=()))
            state[g]=initial.state
            advisories[g]=int(initial.advisory is not None)
        # Receipt from action t is not eligible for request t. The last
        # B-only context from action 18 is first visible to final request 19.
        for request, (kind,) in enumerate(from_trace, 9):
            action_turn=request-1
            for key in gaps:
                ctx = () if kind == "invalid" else (observed(gap=key, ref=action_turn,
                    meaning=token(action_turn), status="unavailable" if kind == "unavailable" else "observed",
                    signal=Signal.CONTEXT),)
                v = reduce_gap(state[key], frame(gap=key, visible=(action_turn,), receipts=ctx,stalled=request<19))
                self.assertEqual((v.phase, v.state.evidence), (Phase.NO_VALIDATED_CAPABILITY, Evidence.UNKNOWN))
                self.assertFalse(v.novel_refs)
                state[key] = v.state
                advisories[key] += int(v.advisory is not None)
        self.assertEqual(advisories, {g: 1 for g in gaps})
        for g in gaps:
            terminal = reduce_gap(state[g], frame(gap=g, stalled=False))
            self.assertEqual(terminal.state, state[g])
            self.assertIsNone(terminal.advisory)

    def test_scoped_admission17_and_foreign_replica_set_control(self):
        current = Gap(("quota_account_comparison","window-a","ReplicaSet/active","namespace/demo","quota"),
                      "current_quota_and_account_certificate")
        foreign = Gap(("quota_account_comparison","window-a","ReplicaSet/elsewhere","namespace/demo","quota"),
                      "current_quota_and_account_certificate")
        # The held-out proof readback attributed the first certificate to
        # -4 with refs -4,-3,-2,-1,4, not to last-occurrence text alone.
        prefix = reduce_gap(None, frame(gap=current, visible=(-3,-2,-1,4)))
        good = reduce_gap(prefix.state, frame(gap=current, visible=(-4,-3,-2,-1,4),
                                             receipts=(observed(gap=current,ref=-4,basis=(-4,-3,-2,-1,4)),)))
        bad = reduce_gap(prefix.state, frame(gap=current, visible=(-4,-3,-2,-1,4),
                                            receipts=(observed(gap=foreign,ref=-4,basis=(-4,-3,-2,-1,4)),)))
        self.assertEqual(good.novel_refs, (-4,))
        self.assertEqual(good.state.evidence, Evidence.INDEPENDENT_INPUT)
        self.assertEqual(bad.state, prefix.state)

    def test_separate_same_window_node_or_selector_question_stays_eligible(self):
        network = reduce_gap(None, frame())
        for kind in ("node_component", "selector_template"):
            sibling = Gap((kind,"window-a","frontend","checkout","configuration"), "independent_comparator")
            other = reduce_gap(None, frame(gap=sibling, caps=(cap(gap=sibling),),
                                           checks=(checker(gap=sibling),)))
            self.assertEqual(other.phase, Phase.TESTABLE)
            kept = reduce_gap(network.state, frame(receipts=(observed(gap=sibling),),
                                                   caps=(cap(gap=sibling),),
                                                   checks=(checker(gap=sibling),)))
            self.assertEqual(kept.state, network.state)


if __name__ == "__main__":
    unittest.main()
