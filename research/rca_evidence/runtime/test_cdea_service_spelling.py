"""Service tool spelling must not relax evidence scope or duplicate checks."""
from types import SimpleNamespace as NS
from itertools import product
import unittest
from unittest.mock import patch
from observation_helpers import service_arguments,resource_type
from cdea_selector_continuation import finish

class ServiceSpelling(unittest.TestCase):
    def test_all_native_service_spellings(self):
        for canonical in ("svc","service","services"):
            for spelling in product(*(set([c,c.upper()]) for c in canonical)):
                self.assertEqual(service_arguments({"resource_type":"".join(spelling)})["resource_type"],"services")
    def test_original_reader_and_nontyped_attributes_untouched(self):
        for k in ("SVC", "svc", "SERVICE", "service", "services", "SeRvIcEs"):
            self.assertEqual(resource_type({"resource_type":k}),k)
        self.assertEqual(service_arguments({"name":"SVC"}),{"name":"SVC"})
    def test_invalid_and_neighboring_resources(self):
        for kind in ("svc "," service","serv","SVCs","serviceaccount","SerViceAccount","endpoints","replica",None,3,[],{}):
            self.assertNotEqual(service_arguments({"resource_type":kind})["resource_type"],"services")
    def test_comparison_view_retains_original_wire_scope(self):
        args={"resource_type":"SVC","namespace":"n","name":"a"};ink=args.copy();ref=service_arguments(args)
        self.assertEqual(ref,service_arguments(dict(args,resource_type="services")));self.assertEqual(args,ink)
        for changed in ({"namespace":"N"},{"name":"A"},{"output_yaml":True}):self.assertNotEqual(ref,service_arguments(args|changed))
    @staticmethod
    def prefix(svc,dep=None,extras=None):
        s=dict(tool="DescribeResource",status="observed",args=svc,step=2);p=dict(tool="DescribeResource",status="observed",args=dep or dict(namespace="n",name="a",resource_type="deployments"),step=-1)
        before=[dict(tool="DescribeResource",status="observed",args=a,step=10+i) for i,a in enumerate(extras or [])]; l=NS(namespace="n",semantic_evaluated=True,entries=before+[s,p], state={"Q":{}})
        with patch("cdea_selector_continuation.selector_context",return_value=[]):return finish(NS(ledger=l),dict(status="read",receipt=p),200)["reason"]
    def test_correct_scopes_pass_comparison_gate_but_no_evidence_is_not_support(self):
        for kind in ("service","services","SVC","SeRvIcEs"):
            self.assertEqual(self.prefix(dict(namespace="n",name="a",resource_type=kind)),"no_unique_existing_selector_hint")
    def test_extra_wrong_scope_name_or_whitespace_do_not_bind(self):
        a=dict(namespace="n",name="a",resource_type="SVC")
        for d in ({"name":"other"},{"namespace":"other"},{"resource_type":"svc "},{"output_yaml":True}):
            self.assertEqual(self.prefix(a|d),"service_deployment_prefix_not_exact")
    def test_semantically_duplicate_receipts_block_even_if_wire_spelling_differs(self):
        a=dict(namespace="n",name="a",resource_type="SVC")
        self.assertEqual(self.prefix(a,extras=[a|{"resource_type":"service"}]),"service_deployment_prefix_not_exact")
        self.assertEqual(self.prefix(a,extras=[a|{"namespace":"other"}]),"no_unique_existing_selector_hint")
