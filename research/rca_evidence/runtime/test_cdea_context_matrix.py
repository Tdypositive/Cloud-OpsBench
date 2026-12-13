from copy import deepcopy
import json
from types import SimpleNamespace as NS
import unittest

from cdea_context_matrix import fold, unfold
from cdea_diagnostic_goals import diagnostic_question_prompt
from cdea_online_state import OnlineLedger
import test_cdea_diagnostic_goals as fixtures
from test_asrs_code_defect import add


class RepeatedMatrixTests(unittest.TestCase):
    def setUp(self):
        fx=fixtures.PlacementQuestionTests()
        fx.setUp()
        self.fx=fx
        self.ledger=OnlineLedger("boutique")
        self.acq=NS(registry=fx.registry,tools=NS(remaining=3))
        add(self.ledger,"GetAlerts",{},fx.ledger.steps[0].observation)
        add(self.ledger,"GetResources",fx.labels,fx.label_raw)
        add(self.ledger,"GetResources",fx.wide,fx.wide_raw)

    def request(self):
        self.ledger.project(self.acq,0,set())
        packet=diagnostic_question_prompt(self.ledger,self.fx.registry,compact=True)
        return json.loads(packet.splitlines()[-1])[0]

    def test_no_cross_turn_reference_needed(self):
        initial=self.request()
        repeated=self.request()
        self.assertIn("rows",initial["location_comparison"])
        self.assertIn("shared_unknown_matrix",repeated["location_comparison"])
        self.assertEqual(unfold(repeated),initial)
        self.assertLess(len(json.dumps(repeated)),len(json.dumps(initial)))
        self.assertEqual(self.request(),repeated)
        self.assertEqual(len(self.ledger.entries),3)

    def test_changed_inputs_and_conflicts_remain_full(self):
        self.request()
        self.request()
        self.acq.registry["NewTool"]=NS(args_schema=None)
        self.assertIn("rows",self.request()["location_comparison"])
        add(self.ledger,"GetResources",self.fx.wide,self.fx.wide_raw.replace("host-y","host-z"))
        self.assertIn("rows",self.request()["location_comparison"])
        self.assertIn("rows",self.request()["location_comparison"])

    def test_validated_path_conflicting_or_bound_verdict_not_hidden(self):
        q=self.request()
        for verdict in ("conflict","supported","refuted"):
            other=deepcopy(q)
            row=other["location_comparison"]["rows"][0]
            next(iter(row["independent_candidate_verdicts"].values()))["M"]=verdict
            self.assertEqual(fold(other),other)
        q["location_comparison"]["rows"][0]["incident_path_refs"]={"path_delay":[7]}
        self.assertEqual(fold(q),q)
