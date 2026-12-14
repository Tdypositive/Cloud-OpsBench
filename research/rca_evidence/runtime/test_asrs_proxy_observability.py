"""A route probe is not a component-to-request causality witness."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch

from asrs_proxy_observability import candidate, scoped_probe, CAUSE

A={"namespace":"example","service_name":"catalog","port":80}
P={"root_cause":CAUSE,"fault_object":"node/source"}
STOP="Service: kube-proxy\nNode: source\n     Active: inactive (dead)"
RUN=STOP.replace("inactive (dead)","active (running)")
PROBE="""=== Service catalog:80 Connectivity test report ===
Debug Pod test results deployed on source: timeout
Connection Failed
Debug Pod test results deployed on control: catalog (10.1.1.2:80) open
Connection Succeeded"""
def proxy(ref,raw,node="source"):
    return dict(step=ref,tool="CheckNodeServiceStatus",args=dict(node_name=node,service_name="kube-proxy")),raw
def network(ref,raw=PROBE,args=A):
    return dict(step=ref,tool="CheckServiceConnectivity",args=args),raw

class ProxyScopeTests(TestCase):
    def run_candidate(self,rows):
        with patch("asrs_proxy_observability.observed_rows",return_value=rows):
            return candidate(NS(namespace="example"),P)
    def test_bound_stopped_process_and_probe_not_global_proof(self):
        out,info=self.run_candidate([proxy(1,STOP),network(2)])
        self.assertEqual(dict(out.conditions),dict(B="supported",M="supported",L="unknown",X="unknown"))
        self.assertEqual(info["proxy_probe_refs"],[2])
        self.assertEqual(info["next_checks"],[])
        self.assertNotIn("bounded_discrimination",info)
    def test_wrong_node_and_cache_miss_do_not_establish_any_condition(self):
        out,info=self.run_candidate([proxy(4,STOP.replace("Node: source","Node: different")), network(2,"Connection failed")])
        self.assertTrue(all(v=="unknown" for v in out.conditions.values()))
        self.assertEqual(info["proxy_probe_refs"],[])
    def test_mismatched_scope_and_conflicting_capture_fail_closed(self):
        out,info=self.run_candidate([proxy(1,STOP),proxy(3,RUN),network(2,args=dict(A,namespace="other"))])
        self.assertEqual(out.conditions["M"],"conflict")
        self.assertEqual(out.conditions["L"],"unknown")
        self.assertEqual(info["proxy_probe_refs"],[])
    def test_repeated_probe_with_mixed_target_result_is_not_contrast(self):
        passing=PROBE.replace("timeout\nConnection Failed","catalog (10.1.1.2:80) open\nConnection Succeeded")
        out,info=self.run_candidate([proxy(1,STOP),network(2),network(3,passing)])
        self.assertEqual(out.conditions["M"],"supported")
        self.assertEqual(info["proxy_probe_refs"],[])
    def test_port_and_peer_alignment(self):
        self.assertEqual(scoped_probe(PROBE,dict(A,port=81),"example"),{})
        self.assertFalse(scoped_probe(PROBE.replace("10.1.1.2:80","10.1.1.2:443"),A,"example"))
        self.assertFalse(scoped_probe(PROBE.replace("on control","on source"),A,"example"))
