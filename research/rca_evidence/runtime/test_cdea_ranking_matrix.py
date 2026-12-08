"""Ranking intervention isolation and six-arm configuration, without provider."""
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

from cdea import Action, Branch, Question, select, ranking_mode,current_ranking
from run_development import RANKED_ARMS,make_plan,verify_plan,ranking,acquisition,acceptance,scored_outcomes
from experiment_preflight import budget_envelope


class RankingMatrixTest(unittest.TestCase):
    def test_context_changes_only_quality_ranking_and_restores_after_failure(self):
        actions=[Action("a",frozenset({"a"})),Action("b",frozenset({"b"}))]
        q=Question("test",(Branch("a",frozenset({"a"}),"ordinary"),
                           Branch("b",frozenset({"b"}),"typed",False,frozenset({"M"}))))
        def decide(strategy):
            return select(q,set(),actions,set(),50,strategy,quality_first=True)
        self.assertEqual(decide("cdea")["selected"],"b")
        full=decide("cdea")
        self.assertEqual(current_ranking(),"quality")
        with self.assertRaises(RuntimeError):
            with ranking_mode("legacy"):
                old=decide("cdea")
                self.assertEqual(old["selected"],"a")
                self.assertEqual(old["pool"],full["pool"])
                self.assertEqual(old["branches"],full["branches"])
                self.assertEqual(decide("direct_fill")["selected"],"a")
                raise RuntimeError("fixture")
        self.assertEqual(current_ranking(),"quality")
        self.assertEqual(decide("cdea"),full)

    def test_ranked_matrix_requires_validator_advisor_and_frozen_budgets(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            case="boutique/admission/41"
            path=root/"benchmark"/case
            path.mkdir(parents=True)
            (path/"metadata.json").write_text("{}")
            (path/"tool_cache.json").write_text("{}")
            options=dict(model="fixture",temperature=.6,qwen=False,tools=100,models=200,
                        diagnostic_tokens=550,review_tokens=550,seed=7,code_revision="abc",ranked_factorial=True)
            with self.assertRaises(ValueError):
                make_plan(root,[case],**options)
            plan=make_plan(root,[case],validator_advisor=True,**options)
            verify_plan(root,plan,"abc")
            self.assertEqual(tuple(plan["arms"]),RANKED_ARMS)
            self.assertEqual(set(plan["assignments"][0]["arms"]),set(RANKED_ARMS))
            self.assertEqual([ranking(a) for a in RANKED_ARMS],["quality","legacy","quality"]*2)
            self.assertEqual([acquisition(a) for a in RANKED_ARMS],["direct_fill","cdea","cdea"]*2)
            self.assertEqual([acceptance(a) for a in RANKED_ARMS],["autonomous"]*3+["graded_bounded"]*3)
            self.assertEqual(budget_envelope(plan)["maximum_model_requests"],1200)
            result=scored_outcomes([case],RANKED_ARMS,{}, {})
            self.assertIn("legacy_cdea_graded->cdea_graded",result["outcome_transitions_all_planned"])
            del plan["advisor_model"]
            with self.assertRaises(ValueError):
                verify_plan(root,plan,"abc")


if __name__=="__main__":
    unittest.main()
