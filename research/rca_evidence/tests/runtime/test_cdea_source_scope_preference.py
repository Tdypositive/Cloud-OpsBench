"""A speculative source listing is not equivalent to a scoped effect."""
import json
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch
from cdea_diagnostic_goals import local_code_effect_scopes, relevant_listed_sources

def offer(app):
    return [dict(tool="GetSourceCode",arguments=dict(app_name=app,file_path="a.go"))]
def records(scope,*,payload=None,ns="team",ref=1,status="observed"):
    if payload is None:
        payload={"total_log_count":5,"total_errors":1,"patterns":[dict(count=1,sample="request processing failed")]}
    return dict(tool="GetErrorLogs",args=dict(namespace=ns,service_name=scope),status=status,step=ref), NS(observation=json.dumps(payload))
def ledger(*pairs):
    return NS(namespace="team",entries=[x[0] for x in pairs],steps=[x[1] for x in pairs],facts=lambda _:[])

class ScopedSourcePreferenceTests(TestCase):
    def decide(self,r,offers,network=(),grounded=()):
        with (patch("cdea_diagnostic_goals.network_questions",return_value=network),
              patch("cdea_diagnostic_goals.independently_grounded_comparison",side_effect=lambda _,a:a in grounded)):
            return relevant_listed_sources(r,offers)
    def test_bound_abnormal_log_preserves_this_scope_not_speculative_other_listing(self):
        r=ledger(records("left"))
        self.assertEqual(local_code_effect_scopes(r),{"left"})
        self.assertEqual(self.decide(r,[offer("right"),offer("left")]),[offer("left")])
    def test_multiple_independently_justified_scopes_survive(self):
        r=ledger(records("left"),records("right",ref=2))
        self.assertEqual(self.decide(r,[offer("right"),offer("left"),offer("third")],grounded=("third",)),
                         [offer("right"),offer("left"),offer("third")])
    def test_absent_wrong_namespace_malformed_and_conflicting_log_are_not_positive(self):
        r=ledger(records("left",ns="other"),records("right",payload={"total_errors":1},ref=2),
                 records("busy",ref=3),records("busy",payload={"total_errors":0},ref=4))
        self.assertEqual(local_code_effect_scopes(r),set())
        v=[offer("left"),offer("right"),offer("busy")]
        self.assertEqual(self.decide(r,v),v)
    def test_generic_error_cannot_override_network_comparison_boundary(self):
        r=ledger(records("left"))
        self.assertEqual(self.decide(r,[offer("left"),offer("right")],
                         network=[{"retransmission_scopes":["node/b"]}],grounded=("right",)),[offer("right")])
