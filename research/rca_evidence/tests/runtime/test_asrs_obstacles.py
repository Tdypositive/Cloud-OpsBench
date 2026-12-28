import json
import unittest
from types import SimpleNamespace
from asrs_obstacles import (comparison_content,code_discrimination,classify,zero_read_reconsideration_key)
from code_semantic_review import validate_response
import test_code_semantic_review as code_fixture
import test_performance_semantic_review as perf_fixture
from test_asrs_code_defect import add

class ObstacleTest(unittest.TestCase):
    def setUp(self):
        self.f=code_fixture.CodeReviewTest()
        self.f.setUp()
        self.f.positive_effect()
        self.c,self.i,self.prepared=self.f.evaluated()
        self.packet=self.prepared["packet"]
        answer=self.f.response(self.packet)
        answer.update(verdict="undetermined",selected_cause=None,effect_id=None,effect_quote=None)
        self.review=validate_response(self.packet,answer)
        self.assertIsNotNone(self.review)
        self.gate={"decision":"abstain","terminal_status":"stalled","acceptance_policy":"observable_sufficient",
            "observable_competition":{"positive_or_unassessed_read_rivals":[],"pending_discriminative_reads":[]}}
    def offers(self,**kw):
        args=dict(ledger=self.f.ledger,candidate=self.c,info=self.i,review=self.review,
                  gate=self.gate,plan={"selected":None},remaining_models=3,used=set())
        return code_discrimination(**(args|kw))
    def test_uncertainty_is_not_missing_evidence_or_refutation(self):
        key,p,offers=self.offers()
        self.assertEqual({r["tool"] for r in offers},{"GetAlerts","GetRecentLogs"})
        self.assertTrue(all(r["basis"]==5 for r in offers))
        self.assertEqual(classify(self.c,self.i,self.gate,self.review,{"state":"reachable"})["kind"],"semantic_uncertainty")
        self.assertIsNone(self.offers(used={key}))
        self.assertEqual(self.offers(remaining_models=0), (key,p,offers))
        self.assertIsNone(self.offers(review=self.review|{"packet_id":"old"}))
        self.assertIsNone(self.offers(review=self.review|{"code_indications":[]}))
        self.assertIsNone(self.offers(gate=self.gate|{"material_rivals":["rival"]}))
        self.assertEqual(self.c.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))
        add(self.f.ledger,"GetAlerts",{},"No active metric anomalies detected at this time.")
        add(self.f.ledger,"GetRecentLogs",{"namespace":"boutique","service_name":"demo"},"[]")
        c,i,p=self.f.evaluated()
        self.assertIsNone(self.offers(candidate=c,info=i))
        self.assertEqual(comparison_content(p["packet"]),comparison_content(self.packet))
    def test_unused_effect_frontier_survives_one_actual_channel_read(self):
        old_key,packet,offers=self.offers()
        self.assertEqual({o["tool"] for o in offers},{"GetAlerts","GetRecentLogs"})
        # An unrelated successful receipt cannot consume a scoped channel
        # or reopen an already offered investigation.
        add(self.f.ledger,"GetRecentLogs",{"namespace":"boutique","service_name":"other"},"[]")
        self.assertIsNone(self.offers(used={old_key}))
        # The model chose only one of two offered channels. A new positive
        # effect changes the packet, but the semantic judgment may remain
        # undetermined. The other channel is still a legitimate obligation.
        add(self.f.ledger,"GetRecentLogs",{"namespace":"boutique","service_name":"demo"},
            json.dumps([json.dumps({"level":"error","message":"new scoped observation"})]))
        c,i,p=self.f.evaluated()
        packet2=p["packet"]
        self.assertNotEqual(comparison_content(packet2),comparison_content(packet))
        answer=self.f.response(packet2)
        answer.update(verdict="undetermined",selected_cause=None,effect_id=None,effect_quote=None)
        review=validate_response(packet2,answer)
        self.assertIsNotNone(review)
        key2,_,remaining=self.offers(candidate=c,info=i,review=review,used={old_key})
        self.assertNotEqual(old_key,key2)
        self.assertEqual([o["tool"] for o in remaining],["GetAlerts"])
        self.assertIsNone(self.offers(candidate=c,info=i,review=review,used={old_key,key2}))
        add(self.f.ledger,"GetAlerts",{},"No active metric anomalies detected at this time.")
        c,i,p=self.f.evaluated()
        self.assertIsNone(self.offers(candidate=c,info=i,review=review,used={old_key,key2}))
        self.assertEqual(c.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))

    def test_material_effect_and_reference_renumbering(self):
        from copy import deepcopy
        p=deepcopy(self.packet)
        p["packet_id"]="changed"
        p["binding_refs"]=[-99]
        p["listing_refs"]=[-98]
        for s in p["sources"]:
            s["ref"]=-s["ref"]
        for e in p["effects"]:
            e["ref"]=-e["ref"]
            e["id"]=100
        self.assertEqual(comparison_content(p),comparison_content(self.packet))
        add(self.f.ledger,"GetRecentLogs",{"namespace":"boutique","service_name":"demo"},
            json.dumps([json.dumps({"level":"error","message":"new scoped observation"})]))
        self.assertNotEqual(comparison_content(self.f.evaluated()[2]["packet"]),comparison_content(self.packet))
    def test_unrelated_new_receipts_do_not_reopen_zero_tool_comparison(self):
        from asrs_performance import performance_conditions
        from performance_semantic_review import prepare_packet
        from native_stop_recovery import reachability
        f=perf_fixture.SemanticReviewTest()
        ledger,cpu,ci=f.fixture()
        def key():
            lead,li=performance_conditions(ledger,{"root_cause":"pod_network_delay","fault_object":"app/app"},observable=True)
            c,i=performance_conditions(ledger,{"root_cause":"pod_cpu_overload","fault_object":"app/app"},observable=True)
            rows=[(lead,li),(c,i)]
            report=reachability(rows,lead.identity,ledger,{},self.gate,remaining_tools=0)
            return zero_read_reconsideration_key(ledger,rows,lead.identity,report)
        before=key()
        self.assertIsNotNone(before)
        add(ledger,"GetRecentLogs",{"namespace":"demo","service_name":"unrelated"},"[]")
        self.assertEqual(key(),before)

if __name__=="__main__":
    unittest.main()
