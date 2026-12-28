import unittest
from asrs_gaps import Gap, gaps, plan
from cdea import Action


def trace(**overrides):
    base = dict(issues=[], conditions={k: {'verdict': 'supported' if k != 'X' else 'unknown'} for k in 'BMLX'},
                competitors={'cpu': {'verdict': 'unknown'}}, exclusion_status='competitor_universe_not_validated')
    base.update(overrides)
    return base


class GapsTest(unittest.TestCase):
    def test_rival_and_coverage_separate(self):
        self.assertEqual(set(gaps(trace())), {Gap('verify:rival:cpu', 'missing'), Gap('verify:competitor_coverage', 'coverage')})

    def test_refuted_candidate_not_force_filled(self):
        t = trace()
        t['conditions']['L']['verdict'] = 'refuted'
        self.assertEqual(gaps(t), [])

    def test_raw_conflict_has_own_goal(self):
        t = trace(issues=['conflicting_request_receipts'])
        self.assertIn(Gap('resolve:conflicting_request_receipts', 'conflict'), gaps(t))

    def test_conflict_priority_and_independence(self):
        s = 'resolve:conflicting_request_receipts'
        goals = [Gap(s, 'conflict'), Gap('verify:rival:cpu', 'missing')]
        actions = [Action('repeat', frozenset({s})), Action('new', frozenset({s})), Action('cpu', frozenset({'verify:rival:cpu'}))]
        self.assertIsNone(plan(goals, {s}, actions, set(), 2)['selected'])
        self.assertEqual(plan(goals, {s}, actions, set(), 2, independent_outputs={('new', s)})['selected'], 'new')
        self.assertIsNone(plan(goals, set(), actions, {'new'}, 2, independent_outputs={('new', s)})['selected'])

    def test_dependencies_do_not_require_reserved_future_reads(self):
        s = 'verify:rival:cpu'
        goals = [Gap(s, 'missing')]
        actions = [Action('identity', frozenset({'uid'})), Action('quota', frozenset({s}), frozenset({'uid'}))]
        for remaining in (0,1,2,100):
            result = plan(goals, set(), actions, set(), remaining)
            self.assertEqual(result['selected'], 'identity')
            self.assertEqual(result['nominal_calls_to_branch'], 2)

    def test_no_goals_no_action(self):
        self.assertIsNone(plan([], set(), [Action('a', frozenset({'x'}))], set(), 3)['selected'])

    def test_rival_conflict_distinct(self):
        t = trace(competitors={'cpu': {'verdict': 'conflict'}})
        self.assertIn(Gap('resolve:rival:cpu', 'conflict'), gaps(t))

    def test_stale_verified_slot_cannot_close_open_goal(self):
        s = 'verify:rival:cpu'
        self.assertEqual(plan([Gap(s, 'missing')], {s}, [Action('a', frozenset({s}))], set(), 1)['selected'], 'a')


if __name__ == '__main__':
    unittest.main()
