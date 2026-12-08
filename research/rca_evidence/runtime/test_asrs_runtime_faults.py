import unittest
from types import SimpleNamespace

from evidence_ledger import EvidenceLedger

from asrs_runtime_faults import (probe_evidence, memory_context, LIVE_PROTOCOL, LIVE_PORT,
                                  READY_PROTOCOL, READY_PORT, MEMORY_LIMIT, runtime_conditions)


class RuntimeProbeTest(unittest.TestCase):
    def pod(self, live, ready, events, *, readiness=True, restart=2):
        state = "True" if readiness else "False"
        return ("Name: p\nNamespace: demo\nStatus: Running\nIP: 10.0.0.1\n"
                "Containers:\n  server:\n    Port: 9555/TCP\n    State: Running\n"
                f"    Ready: {state}\n    Restart Count: {restart}\n"
                f"    Liveness: {live} delay=5s timeout=1s period=10s #success=1 #failure=3\n"
                f"    Readiness: {ready} delay=5s timeout=1s period=10s #success=1 #failure=3\n"
                f"Conditions:\n  Ready {state} \nVolumes:\n  kube-api-access-abc:\n"
                "    Type: Projected\nEvents:\n" + events)

    def test_protocol_restart_requires_matching_probe_and_container(self):
        event = ('  Warning Unhealthy 1s kubelet Liveness probe failed: Get "http://10.0.0.1:9555/": '
                 'malformed HTTP response "\\x00"\n'
                 "  Normal Killing 1s kubelet Container server failed liveness probe, will be restarted\n")
        raw = self.pod("http-get http://:9555/", "grpc <pod>:9555 ", event)
        self.assertEqual(probe_evidence(raw)["mechanisms"], [LIVE_PROTOCOL])
        self.assertEqual(probe_evidence(raw)["linked"], [LIVE_PROTOCOL])
        self.assertEqual(probe_evidence(raw.replace("Container server failed", "Container other failed"))["linked"], [])
        self.assertEqual(probe_evidence(raw.replace("10.0.0.1:9555", "10.0.0.2:9555"))["mechanisms"], [])

    def test_readiness_protocol_requires_current_unready(self):
        event = ('Warning Unhealthy 2s kubelet Readiness probe failed: Get "http://10.0.0.1:9555/": '
                 'malformed HTTP status code "\\x00"\n')
        raw = self.pod("grpc <pod>:9555 ", "http-get http://:9555/", event, readiness=False, restart=0)
        self.assertEqual(probe_evidence(raw)["linked"], [READY_PROTOCOL])
        self.assertEqual(probe_evidence(raw.replace("Ready False", "Ready True").replace("Ready: False", "Ready: True"))["linked"], [])

    def test_port_mismatch_does_not_prove_missing_listener(self):
        for kind, live, ready, cause in (
                ("Liveness", "grpc <pod>:9556 ", "grpc <pod>:9555 ", LIVE_PORT),
                ("Readiness", "grpc <pod>:9555 ", "grpc <pod>:9556 ", READY_PORT)):
            raw = self.pod(live, ready, f'Warning Unhealthy 2s kubelet {kind} probe failed: '
                           'timeout: failed to connect service "10.0.0.1:9556" within 1s: context deadline exceeded\n',
                           readiness=False)
            self.assertEqual(probe_evidence(raw)["mechanisms"], [cause])
            self.assertEqual(probe_evidence(raw)["linked"], [])

    def test_unknown_probe_and_multicontainer_are_not_certified(self):
        raw = self.pod("grpc <pod>:9555 ", "grpc <pod>:9555 ",
                       "Warning Unhealthy 1s kubelet Liveness probe failed: timeout\n")
        self.assertEqual(probe_evidence(raw)["mechanisms"], [])
        raw = self.pod("http-get http://:9555/", "grpc <pod>:9555 ",
                       'Warning Unhealthy 1s kubelet Liveness probe failed: Get "http://10.0.0.1:9555/": malformed HTTP response\n')
        self.assertEqual(probe_evidence(raw.replace("Conditions:", "  sidecar:\n    State: Running\nConditions:"))["mechanisms"], [])

    def test_oom_hint_and_limit_not_causal_proof(self):
        raw = ("    Limits:\n      cpu: 100m\n      memory: 5Mi\n"
               "    Requests:\n      memory: 5Mi\n"
               "Warning FailedCreatePodSandBox 2s kubelet container init was OOM-killed (memory limit too low?)\n")
        context = memory_context(raw)
        self.assertEqual(context["memory_limit_bytes"], "5242880")
        self.assertTrue(context["sandbox_oom_hint"])
        self.assertEqual(context["causal_limit_attribution"], "unverified")


class RuntimeBindingTest(unittest.TestCase):
    def setUp(self):
        self.ledger = EvidenceLedger("demo")
        self.raw = ("Name: app-rs-p\nNamespace: demo\nLabels: app=app\n"
                    "Controlled By: ReplicaSet/app-rs\nStatus: Running\nIP: 10.0.0.1\n"
                    "Containers:\n  server:\n    Port: 9555/TCP\n    State: Running\n"
                    "    Ready: True\n    Restart Count: 2\n"
                    "    Liveness: http-get http://:9555/ delay=5s timeout=1s period=10s\n"
                    "    Readiness: grpc <pod>:9555 delay=5s timeout=1s period=10s\n"
                    "Conditions:\n  Ready True\nEvents:\n"
                    'Warning Unhealthy 1s kubelet Liveness probe failed: Get "http://10.0.0.1:9555/": malformed HTTP response\n'
                    "Normal Killing 1s kubelet Container server failed liveness probe, will be restarted\n")

    def append(self, kind, name, raw):
        self.ledger.append(SimpleNamespace(step_id=len(self.ledger.entries) + 1,
            action_name="DescribeResource", action_input={"resource_type": kind, "name": name, "namespace": "demo"},
            observation=raw, error=None))

    def owners(self):
        self.append("replicasets", "app-rs", "Name: app-rs\nNamespace: demo\nControlled By: Deployment/app\n")
        self.append("deployments", "app", "Name: app\nNamespace: demo\nNewReplicaSet: app-rs (1/1 replicas created)\n")

    def evaluate(self, cause=LIVE_PROTOCOL, target="app/app"):
        return runtime_conditions(self.ledger, {"root_cause": cause, "fault_object": target})

    def test_complete_owner_chain_required_for_runtime_evidence(self):
        self.append("pods", "app-rs-p", self.raw)
        candidate, info = self.evaluate()
        self.assertTrue(all(v == "unknown" for v in candidate.conditions.values()))
        self.assertEqual(info["next_checks"][0]["arguments"]["name"], "app-rs")
        self.owners()
        candidate, _ = self.evaluate()
        self.assertEqual(candidate.conditions, dict(B="supported", M="supported", L="supported", X="unknown"))
        self.assertEqual(candidate.linkage.positive, {1, 2, 3})
        self.assertTrue(all(v == "unknown" for v in self.evaluate(target="app/other")[0].conditions.values()))

    def test_liveness_port_link_requires_positive_same_pod_connectivity(self):
        raw = self.raw.replace("Liveness: http-get http://:9555/", "Liveness: grpc <pod>:9556")
        raw = raw.replace("  Ready True\n", "  Ready True\n  ContainersReady True\n")
        raw = raw.replace('Get "http://10.0.0.1:9555/": malformed HTTP response',
                          'timeout: failed to connect service "10.0.0.1:9556" within 1s: context deadline exceeded')
        self.append("pods","app-rs-p",raw)
        self.owners()
        c, info = self.evaluate(LIVE_PORT)
        self.assertEqual(c.conditions, dict(B="supported",M="supported",L="unknown",X="unknown"))
        self.assertEqual(info["next_checks"][0]["tool"],"CheckServiceConnectivity")
        self.assertEqual(info["next_checks"][0]["arguments"]["port"],9555)
        self.ledger.append(SimpleNamespace(step_id=4,action_name="CheckServiceConnectivity",
            action_input={"namespace":"demo","service_name":"app","port":9555},
            observation="app (10.0.0.1:9555) open\nConnection Succeeded",error=None))
        c, info = self.evaluate(LIVE_PORT)
        self.assertEqual(c.conditions,dict(B="supported",M="supported",L="supported",X="unknown"))
        self.assertEqual(c.linkage.positive,{1,2,3,4})
        self.assertEqual(info["port_effect_corroboration"]["failed_port"],9556)
        self.assertEqual(self.evaluate(LIVE_PROTOCOL)[0].conditions["X"],"refuted")

    def test_other_ip_or_cache_miss_does_not_link_port_failure(self):
        raw = self.raw.replace("Liveness: http-get http://:9555/", "Liveness: grpc <pod>:9556")
        raw = raw.replace("  Ready True\n", "  Ready True\n  ContainersReady True\n")
        raw = raw.replace('Get "http://10.0.0.1:9555/": malformed HTTP response',
                          'timeout: failed to connect service "10.0.0.1:9556" within 1s: context deadline exceeded')
        self.append("pods","app-rs-p",raw)
        self.owners()
        for ref,observation in ((4,"app (10.0.0.2:9555) open\nConnection Succeeded"),
                                (5,"Connection Failed")):
            self.ledger.append(SimpleNamespace(step_id=ref,action_name="CheckServiceConnectivity",
                action_input={"namespace":"demo","service_name":"app","port":9555},
                observation=observation,error=None))
            c, info = self.evaluate(LIVE_PORT)
            self.assertEqual(c.conditions["L"],"unknown")
            self.assertEqual(info["next_checks"],[])

    def test_same_declared_probe_port_is_only_a_capture_counterwitness(self):
        self.append("pods", "app-rs-p", self.raw)
        self.owners()
        rival, details = self.evaluate(LIVE_PORT)
        self.assertEqual(rival.conditions["M"], "unknown")
        self.assertEqual(details["capture_counterwitness"]["refs"], [1,2,3])
        self.assertEqual(details["capture_counterwitness"]["probe"], "liveness")
        self.assertEqual(details["capture_counterwitness"]["limit"], "declared_port_only_not_listener_or_attempt_bound")

    def test_conflicting_pod_source_blocks_linkage(self):
        self.append("pods", "app-rs-p", self.raw)
        self.owners()
        self.append("pods", "app-rs-p", self.raw.replace("Restart Count: 2", "Restart Count: 0"))
        candidate, _ = self.evaluate()
        self.assertEqual(candidate.binding.verdict, "conflict")
        self.assertEqual(candidate.binding.source_conflicts, {1, 4})
        self.assertEqual(candidate.linkage.verdict, "unknown")

    def test_bound_sandbox_oom_does_not_prove_memory_limit_cause(self):
        raw = ("Name: app-rs-p\nNamespace: demo\nLabels: app=app\n"
               "Controlled By: ReplicaSet/app-rs\nStatus: Pending\nContainers:\n"
               "  server:\n    State: Waiting\n      Reason: ContainerCreating\n    Ready: False\n"
               "    Limits:\n      memory: 5Mi\nEvents:\n"
               "Warning FailedCreatePodSandBox 2s kubelet container init was OOM-killed (memory limit too low?)\n")
        self.append("pods", "app-rs-p", raw)
        self.owners()
        candidate, info = self.evaluate(MEMORY_LIMIT)
        self.assertEqual(candidate.conditions, dict(B="supported", M="unknown", L="unknown", X="unknown"))
        self.assertEqual(info["memory_context"]["memory_limit_bytes"], "5242880")
        self.assertTrue(info["memory_context"]["sandbox_oom_hint"])


    def graded(self, cause):
        from asrs_snapshot import evaluate_snapshot_candidates
        from asrs_bounded import graded_decide
        rows = evaluate_snapshot_candidates(self.ledger,
            [{"root_cause":cause,"fault_object":"app/app"}],None,{})
        return graded_decide(rows,proposed=cause+"@app/app",format_valid=True,
                             remaining_tools=0,remaining_models=0), rows

    def test_liveness_protocol_certificate_needs_current_ready_peer(self):
        from asrs_decision import decide
        from asrs_bounded import bounded_certificate
        self.append("pods","app-rs-p",self.raw.replace("  Ready True\n","  Ready True\n  ContainersReady True\n"))
        self.owners()
        result, rows = self.graded(LIVE_PROTOCOL)
        self.assertEqual(result["decision"],"accept")
        cert = result["bounded_certificate"]
        self.assertEqual(cert["domain"],"captured_liveness_peer_configuration_predicates")
        self.assertEqual(cert["global_exclusion"],"unknown")
        self.assertEqual(set(cert["rival_counterwitnesses"]),{LIVE_PORT})
        self.assertIn("liveness_probe_incorrect_timing",cert["outside_domain_causes"])
        strict = decide([c for c,_ in rows],scope="snapshot",proposed=LIVE_PROTOCOL+"@app/app",
            format_valid=True,remaining_tools=0,remaining_models=0)
        self.assertEqual(strict["decision"],"abstain")
        lead, info = rows[0]
        proof = dict(info["bounded_discrimination"],rival_counterwitnesses={})
        self.assertIsNone(bounded_certificate(lead,dict(info,bounded_discrimination=proof)))

    def test_liveness_port_certificate_requires_independent_same_pod_connectivity(self):
        raw = self.raw.replace("Liveness: http-get http://:9555/","Liveness: grpc <pod>:9556")
        raw = raw.replace("  Ready True\n","  Ready True\n  ContainersReady True\n")
        raw = raw.replace('Get "http://10.0.0.1:9555/": malformed HTTP response',
            'timeout: failed to connect service "10.0.0.1:9556" within 1s: context deadline exceeded')
        self.append("pods","app-rs-p",raw)
        self.owners()
        self.assertIsNone(self.graded(LIVE_PORT)[0]["bounded_certificate"])
        self.ledger.append(SimpleNamespace(step_id=4,action_name="CheckServiceConnectivity",
            action_input={"namespace":"demo","service_name":"app","port":9555},
            observation="app (10.0.0.1:9555) open\nConnection Succeeded",error=None))
        result,_ = self.graded(LIVE_PORT)
        self.assertEqual(result["decision"],"accept")
        self.assertEqual(result["bounded_certificate"]["coverage_refs"],[1,2,3,4])
        self.assertEqual(set(result["bounded_certificate"]["rival_counterwitnesses"]),{LIVE_PROTOCOL})
        self.ledger.append(SimpleNamespace(step_id=5,action_name="CheckServiceConnectivity",
            action_input={"namespace":"demo","service_name":"app","port":9555},
            observation="Connection Failed",error=None))
        self.assertIsNone(self.graded(LIVE_PORT)[0]["bounded_certificate"])

    def test_liveness_certificate_not_created_when_peer_or_effect_is_uncertain(self):
        good = self.raw.replace("  Ready True\n","  Ready True\n  ContainersReady True\n")
        variants = [self.raw,good.replace("Ready: True","Ready: False"),
            good.replace("Container server failed","Container other failed"),
            good + "Warning Unhealthy 1s kubelet Readiness probe failed: timeout\n",
            good.replace("    Restart Count: 2","    Last State: Terminated\n      Reason: OOMKilled\n    Restart Count: 2")]
        # A false container readiness field must not be hidden by stale
        # positive Pod conditions.
        variants[1] = variants[1].replace("  Ready True\n","  Ready False\n")
        for raw in variants:
            with self.subTest(raw=raw):
                self.setUp()
                self.append("pods","app-rs-p",raw)
                self.owners()
                result,_ = self.graded(LIVE_PROTOCOL)
                self.assertIsNone(result["bounded_certificate"])
                self.assertNotEqual(result["decision"],"accept")

    def test_probe_certificate_does_not_discharge_other_material_candidate(self):
        from asrs_decision import Candidate, Finding
        from asrs_bounded import graded_decide
        self.append("pods","app-rs-p",self.raw.replace("  Ready True\n","  Ready True\n  ContainersReady True\n"))
        self.owners()
        _, rows = self.graded(LIVE_PROTOCOL)
        p = Finding(frozenset({1}))
        rows.append((Candidate("other@app/other","snapshot",p,p,Finding(),Finding()),
                    {"candidate_source":"draft","competition_scope_key":["other"]}))
        result = graded_decide(rows,proposed=LIVE_PROTOCOL+"@app/app",format_valid=True,
                               remaining_tools=0,remaining_models=0)
        self.assertEqual(result["decision"],"abstain")
        self.assertIn("other@app/other",result["material_rivals"])



    def observable_refusal_pod(self):
        raw = self.raw.replace("Liveness: http-get http://:9555/", "Liveness: grpc <pod>:9556")
        raw = raw.replace("  Ready True\n", "  Ready True\n  ContainersReady True\n")
        return raw.replace('Get "http://10.0.0.1:9555/": malformed HTTP response',
            'rpc error: dial tcp 10.0.0.1:9556: connect: connection refused')

    def observable_port_rows(self, raw):
        from asrs_snapshot import evaluate_snapshot_candidates
        self.append("pods","app-rs-p",raw)
        self.owners()
        proposal={"root_cause":LIVE_PORT,"fault_object":"app/app"}
        return (evaluate_snapshot_candidates(self.ledger,[proposal],None,{}),
                evaluate_snapshot_candidates(self.ledger,[proposal],None,{},observable=True))

    def test_observable_refusal_path_preserves_historical_linkage(self):
        old,new=self.observable_port_rows(self.observable_refusal_pod())
        self.assertEqual(old[0][0].conditions["L"],"unknown")
        self.assertEqual(new[0][0].conditions["L"],"supported")
        self.assertEqual(new[0][0].linkage.positive,{1,2,3})
        self.assertEqual(new[0][0].conditions["X"],"unknown")
        self.assertEqual(new[0][1]["observable_linkage"]["predicate"],
                         "bound_wrong_endpoint_refusal_ready_peer_and_liveness_restart")
        self.assertEqual(new[0][1]["next_checks"],[])
        from asrs_bounded import graded_decide
        gate=graded_decide(new,proposed=LIVE_PORT+"@app/app",format_valid=True,
                           remaining_tools=0,remaining_models=0,observable=True)
        self.assertEqual(gate["decision"],"accept")

    def test_observable_refusal_requires_exact_endpoint_ready_peer_and_effect(self):
        raw=self.observable_refusal_pod()
        for variant in (raw.replace("connection refused","timeout"),
                        raw.replace("dial tcp 10.0.0.1:9556","dial tcp 10.0.0.2:9556"),
                        raw.replace("Ready: True","Ready: False"),
                        raw.replace("Container server failed","Container other failed"),
                        raw+"Warning Unhealthy 1s kubelet Readiness probe failed: timeout\n",
                        raw.replace("    Restart Count: 2","    Last State: Terminated\n      Reason: OOMKilled\n    Restart Count: 2")):
            with self.subTest(variant=variant):
                self.setUp()
                _,new=self.observable_port_rows(variant)
                self.assertNotEqual(new[0][0].conditions["L"],"supported")

    def test_observable_refusal_does_not_override_attempted_peer_source(self):
        self.observable_port_rows(self.observable_refusal_pod())
        self.ledger.append(SimpleNamespace(step_id=4,action_name="CheckServiceConnectivity",
            action_input={"namespace":"demo","service_name":"app","port":9555},
            observation="Connection Failed",error=None))
        candidate,info=runtime_conditions(self.ledger,{"root_cause":LIVE_PORT,"fault_object":"app/app"},observable=True)
        self.assertEqual(candidate.conditions["L"],"unknown")
        self.assertNotIn("observable_linkage",info)



    def test_fixed_prefix_recomputes_observable_linkage_from_same_ledger(self):
        from fixed_prefix_review import compare_prefix
        self.observable_port_rows(self.observable_refusal_pod())
        before = list(self.ledger.entries)
        result = compare_prefix(self.ledger, [{"root_cause": LIVE_PORT, "fault_object": "app/app"}],
                                SimpleNamespace(component=None), {})
        self.assertEqual(result["graded_bounded"]["conditions"][LIVE_PORT+"@app/app"]["L"],"unknown")
        self.assertEqual(result["observable_sufficient"]["conditions"][LIVE_PORT+"@app/app"]["L"],"supported")
        self.assertEqual(self.ledger.entries,before)
        self.assertEqual(result["new_model_calls"],0)
        self.assertEqual(result["new_tool_calls"],0)


if __name__ == "__main__":
    unittest.main()
