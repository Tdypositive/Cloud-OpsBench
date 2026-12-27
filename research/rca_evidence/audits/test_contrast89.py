"""Adversarial and scope controls for the offline evidence layer."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace as NS

from contrast89 import (ANTI, CORDON, SELECTOR, TAINT, address_deltas, code_signals, comparisons,
                        packet, peer_selector, plan, ports, route, verification)
from test_evidence88 import append, empty, REG


def services(l,port=100,ns="n"):
    append(l,"GetResources","NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE\n"
           "entry ClusterIP 10.1.0.2 <none> 90/TCP 3s\n"
           f"backend ClusterIP 10.1.0.1 <none> {port}/TCP 3s",namespace=ns,resource_type="services")


def pod(port=101):
    return ("Name: p\nNamespace: n\nLabels: app=unit\nIP: 10.1.0.3\nControlled By: ReplicaSet/r\n"
            "Status: Running\nContainers:\n  client:\n    Environment:\n"
            f"      DEST: backend:{port}\nConditions:\n  Ready   True\n")


def chain(port=101,owner="Deployment/work",ip="10.1.0.3",labels="unit",extra=""):
    l=empty()
    services(l)
    append(l,"GetErrorLogs","lookup entry on resolver: no such host",namespace="n")
    append(l,"DescribeResource","Name: entry\nNamespace: n\nSelector: app=unit\nEndpoints: 10.1.0.3:90"+extra,
           namespace="n",name="entry",resource_type="services")
    append(l,"GetResources","NAME READY STATUS RESTARTS AGE IP NODE\np 1/1 Running 0 1m 10.1.0.3 node",
           namespace="n",resource_type="pods",output_wide=True)
    append(l,"DescribeResource",pod(port).replace("10.1.0.3",ip).replace("app=unit","app="+labels),
           namespace="n",resource_type="pod",name="p")
    append(l,"DescribeResource","Name: r\nNamespace: n\nControlled By: "+owner,
           namespace="n",resource_type="rs",name="r")
    return l


def mixed():
    l=empty()
    append(l,"DescribeResource","Name: p\nNamespace: n\nStatus: Pending\nLabels: app=unit\n"
           "Events:\n Warning FailedScheduling 1m default-scheduler 0/3 nodes are available: "
           "1 node(s) were unschedulable, 2 node(s) didn't match pod anti-affinity rules.",
           name="p",namespace="n",resource_type="pod")
    return l


def rule(selector,**kwargs):
    term=dict(labelSelector=selector,topologyKey="top",**kwargs)
    return dict(podAntiAffinity=dict(requiredDuringSchedulingIgnoredDuringExecution=[term]))


class Route(unittest.TestCase):
    def test_bound_discrepancy(self):
        wire,result=route(chain(),REG)
        self.assertIsNone(wire)
        self.assertEqual(result["fault_object"],"app/work")
        self.assertEqual(result["refs"],[1,2,3,4,5,6])
        self.assertNotIn("flags",result)

    def test_name_transfer(self):
        self.assertEqual(route(chain(owner="Deployment/renamed"),REG)[1]["fault_object"],"app/renamed")

    def test_no_delta(self):
        self.assertEqual(route(chain(100),REG),(None,None))

    def test_unrelated_pod(self):
        for l in (chain(labels="different"),chain(ip="10.2.0.9"),chain(owner="Job/work")):
            self.assertEqual(route(l,REG),(None,None))

    def test_ambiguous_endpoint(self):
        for extra in (",10.1.0.2:90","\nEndpoints: 10.1.0.4:90"):
            self.assertEqual(route(chain(extra=extra),REG),(None,None))

    def test_no_cross_namespace_port(self):
        l=empty()
        services(l,ns="other")
        self.assertFalse(ports(l))

    def test_port_conflict(self):
        l=chain()
        services(l,102)
        self.assertFalse(route(l,REG)[1])

    def test_no_sidecar_or_template_extrapolation(self):
        for raw in (pod().replace("  client:","  another:\n  client:"),pod().replace("Environment:","Annotations:"),
                    pod().replace("backend:101","https://backend:101"),pod().replace("backend:101","backend:70000")):
            self.assertFalse(address_deltas(raw,{"backend":(3,{100})}))

    def test_cross_host(self):
        l=chain()
        append(l,"GetErrorLogs","lookup backend on resolver: no such host",namespace="n")
        self.assertEqual(route(l,REG),(None,None))

    def test_conflicting_owner(self):
        l=chain()
        append(l,"DescribeResource","Name: r\nNamespace: n\nControlled By: Deployment/conflict",
               namespace="n",name="r",resource_type="replicaset")
        self.assertEqual(route(l,REG),(None,None))

    def test_conflicts_block_output(self):
        l=chain()
        l.state["conflicts"]=[1]
        self.assertFalse(packet(l,REG))
        self.assertEqual(plan(l,REG,"combined"),("conflict",None))


class Evidence(unittest.TestCase):
    def test_busy_wait(self):
        loop="begin := time.Now()\nfor { if time.Now().Sub(begin) > 4*time.Second { break } }"
        self.assertEqual(code_signals(loop),["code_busy_loop"])
        self.assertFalse(code_signals(loop.replace("Sub(begin)","Sub(end)")))

    def test_no_string_or_comment(self):
        loop="a := time.Now(); for { if time.Now().Sub(a) > 4*time.Second { break } }".replace(";","")
        for raw in ("// "+loop,"/* "+loop+" */",'var s = "'+loop+'"',"var s = "+chr(96)+loop+chr(96)):
            self.assertFalse(code_signals(raw))

    def test_distinct_leads(self):
        raw="time.Sleep(t)\nfor n:=0;n<4;n++ { f,_:=os.Open(p); r.ReadAll() }"
        self.assertEqual(set(code_signals(raw)),{"code_artificial_delay","code_excessive_file_reads"})
        self.assertFalse(code_signals(raw.replace("<4","<1")))

    def test_unlisted_source(self):
        l=empty()
        append(l,"GetSourceCode","for n:=0;n<4;n++ { f,_:=os.Open(p); r.ReadAll() }",
               file_path="a.go",app_name="unit")
        self.assertFalse(packet(l,REG))

    def test_restart_contradictions(self):
        for reason in ("Error","OOMKilled"):
            l=empty()
            append(l,"DescribeResource",f"Name: p\nNamespace: n\n Reason: {reason}\n Exit Code: 137\n"
                   " Liveness: grpc delay=1s timeout=1s period=2s #success=1 #failure=1\nEvents:\n"
                   " Warning Unhealthy 5s kubelet Liveness probe failed: timeout: missed\n"
                   " Normal Killing 4s kubelet Container c failed liveness probe, will be restarted",
                   namespace="n",name="p",resource_type="pods")
            item,=packet(l,REG)
            self.assertEqual(item["explicit_oom"],reason=="OOMKilled")
            self.assertNotIn("root_cause",item)

    def test_no_inferred_kill(self):
        l=empty()
        append(l,"DescribeResource","Name: p\nNamespace: n\n Exit Code: 137\nEvents:\n",
               namespace="n",name="p",resource_type="pods")
        self.assertFalse(packet(l,REG))

    def test_no_score_inputs(self):
        with self.assertRaises(ValueError):
            plan(empty(),REG,"correct")


class Placement(unittest.TestCase):
    def test_required_only(self):
        self.assertIsNone(peer_selector({"podAntiAffinity":{"preferredDuringSchedulingIgnoredDuringExecution":[]}},"n"))
        self.assertEqual(peer_selector(rule({"matchLabels":{"k":"v"}}),"n"),("k=v","top"))

    def test_namespace_and_operators(self):
        expr={"key":"zone","operator":"In","values":["hot"]}
        selector=dict(matchExpressions=[expr])
        self.assertEqual(peer_selector(rule(selector),"n"),("zone=hot","top"))
        for change in (dict(namespaces=["other"]),dict(namespaceSelector={}),dict(matchLabelKeys=["version"])):
            self.assertIsNone(peer_selector(rule(selector,**change),"n"))
        for change in (dict(values=["cold","hot"]),dict(operator="NotIn")):
            self.assertIsNone(peer_selector(rule(dict(matchExpressions=[expr|change])),"n"))

    def test_incomplete_comparison(self):
        alone=dict(root_cause=CORDON,fault_object="app/unit")
        unrelated=dict(root_cause=ANTI,fault_object="app/other")
        out=verification(mixed(),[alone,unrelated])
        self.assertEqual(out["alternatives"],[unrelated])
        self.assertEqual(out["issues"][0]["open"],1)

    def test_no_ordering_authority(self):
        options=[dict(root_cause=k,fault_object="app/unit") for k in (ANTI,CORDON)]
        for order in (options,options[::-1]):
            self.assertEqual(verification(mixed(),order)["alternatives"],order)

    def test_scope_mismatch(self):
        l=empty()
        for i,k in enumerate((CORDON,SELECTOR)):
            c=NS(identity=k+"@app/u",conditions=dict(B="supported",M="supported"))
            info=dict(candidate_source="observed",competition_scope_key=[i],
                      displayed_removal_witnesses={CORDON:["a"],SELECTOR:["b"],TAINT:[]})
            l.evaluated.append((c,info))
        self.assertFalse(comparisons(l))

    def test_conflict_reuse_tie(self):
        for reason in ("conflict","reuse","unresolved_tie"):
            with patch("contrast89.prior",return_value=(reason,None)):
                self.assertEqual(plan(mixed(),REG,"combined"),(reason,None))

    def test_no_prefix_overwrite(self):
        l=mixed()
        before=list(l.steps)
        packet(l,REG)
        self.assertEqual(l.steps,before)


if __name__=="__main__":
    unittest.main()
