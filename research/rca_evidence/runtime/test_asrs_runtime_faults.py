import unittest

from asrs_runtime_faults import (probe_evidence, memory_context, LIVE_PROTOCOL, LIVE_PORT,
                                  READY_PROTOCOL, READY_PORT)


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


if __name__ == "__main__":
    unittest.main()
