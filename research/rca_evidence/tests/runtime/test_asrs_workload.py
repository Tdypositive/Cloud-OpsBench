"""Independent local workload checks; no model, label or archive access."""
import unittest
from types import SimpleNamespace
from evidence_ledger import EvidenceLedger
from asrs_workload import (SELECTOR, PORT, PROTOCOL, DNS, IMAGE, PULL_SECRET,
                           image_failure, service_conditions, startup_conditions)


class WorkloadTest(unittest.TestCase):
    def setUp(self):
        self.ledger = EvidenceLedger("demo")
        self.app = "app"
        self.name = "app-rs-p"
        self.image = "registry.example.net/app:v1"
        self.base = ("Name: app-rs-p\nNamespace: demo\nLabels: app=app\n"
                     "        pod-template-hash=abc\n"
                     "Controlled By: ReplicaSet/app-rs\n")
        self.running = (self.base + "Status: Running\nIP: 10.0.0.1\n"
                        "Containers:\n  main:\n    Port: 8080/TCP\n"
                        "    State: Running\n    Ready: True\n"
                        "    Readiness: grpc <pod>:8080  delay=5s\n"
                        "Conditions:\n  Ready True\n  ContainersReady True\n")

    def append(self, kind, name, raw):
        self.ledger.append(SimpleNamespace(step_id=len(self.ledger.entries) + 1,
            action_name="DescribeResource", action_input={"resource_type": kind,
                "name": name, "namespace": "demo"}, observation=raw, error=None))

    def owners(self):
        self.append("replicasets", "app-rs",
                    "Name: app-rs\nNamespace: demo\nControlled By: Deployment/app\n")
        self.append("deployments", "app", "Name: app\nNamespace: demo\nNewReplicaSet: app-rs (1/1 replicas created)\n")

    def service(self, *, selector="app=app", port=8080, proto="TCP", endpoint="10.0.0.1:8080"):
        self.append("services", "app", f"Name: app\nNamespace: demo\nSelector: {selector}\n"
                    f"Port: grpc 80/{proto}\nTargetPort: {port}/{proto}\nEndpoints: {endpoint}\n")

    def evaluate(self, cause, *, startup=False):
        fn = startup_conditions if startup else service_conditions
        candidate, info = fn(self.ledger, {"root_cause": cause, "fault_object": "app/app"})
        return {k: v.value for k, v in candidate.conditions.items()}, info

    def waiting(self, error, extra=""):
        return (self.base + "Status: Pending\nContainers:\n  main:\n"
                f"    Image: {self.image}\n    State: Waiting\n"
                "      Reason: ErrImagePull\n    Ready: False\nEvents:\n"
                f'  Warning Failed 3s kubelet Failed to pull image "{self.image}": {error}\n' + extra)

    def test_selector_needs_active_owner_and_endpoint_impact(self):
        self.append("pods", self.name, self.running)
        self.service(selector="application=app", endpoint="")
        verdicts, info = self.evaluate(SELECTOR)
        self.assertEqual(verdicts["B"], "unknown")
        self.assertEqual(info["next_checks"][0]["arguments"]["name"], "app-rs")
        self.owners()
        verdicts, _ = self.evaluate(SELECTOR)
        self.assertEqual(verdicts, dict(B="supported", M="supported", L="supported", X="unknown"))

    def test_missing_service_check_requires_observed_backend_identity(self):
        verdicts, info = self.evaluate(SELECTOR)
        self.assertEqual(info["next_checks"], [])
        self.append("pods", self.name, self.running)
        self.owners()
        verdicts, info = self.evaluate(SELECTOR)
        self.assertEqual(verdicts["B"], "unknown")
        self.assertEqual(info["next_checks"][0]["arguments"]["name"], "app")
        self.assertEqual(info["next_checks"][0]["basis"], 3)
        self.service(selector="application=app", endpoint="")
        self.assertEqual(self.evaluate(SELECTOR)[0]["L"], "supported")

    def test_unobserved_listener_is_not_proven_absent(self):
        self.append("pods", self.name, self.running)
        self.owners()
        self.service(port=8081, endpoint="10.0.0.1:8081")
        self.ledger.append(SimpleNamespace(step_id=5, action_name="CheckServiceConnectivity",
            action_input={"namespace": "demo", "service_name": "app", "port": 80},
            observation="Connection Failed", error=None))
        verdicts, info = self.evaluate(PORT)
        self.assertEqual(verdicts, dict(B="supported", M="supported", L="unknown", X="unknown"))
        self.assertEqual(info["link_limit"], "alternative_target_listener_not_independently_excluded")

    def named_route(self, *, target="http-main", owner=True):
        self.append("pods", self.name, self.running)
        if owner:
            self.owners()
        self.append("services", "app",
            "Name: app\nNamespace: demo\nSelector: app=app\nPort: http 80/TCP\n"
            f"TargetPort: {target}/TCP\nEndpoints: <unknown>\n")

    def named_template(self, *, name="grpc-main", label="app", sidecar=False):
        import yaml
        c = {"name":"main","ports":[{"name":name,"containerPort":8080}]}
        config = {"containers":[c]}
        if sidecar:
            config["initContainers"] = [{"name":"proxy","restartPolicy":"Always",
                "ports":[{"name":"http-main","containerPort":8081}]}]
        doc={"kind":"Deployment","metadata":{"name":"app","namespace":"demo"},
             "spec":{"template":{"metadata":{"labels":{"app":label}},"spec":config}}}
        self.ledger.append(SimpleNamespace(step_id=len(self.ledger.entries)+1,
            action_name="GetAppYAML",action_input={"app_name":"app"},
            observation=yaml.safe_dump(doc),error=None))

    def test_named_service_target_requests_only_the_bound_template(self):
        self.named_route()
        verdict,info = self.evaluate(PORT)
        self.assertEqual(verdict,dict(B="supported",M="unknown",L="unknown",X="unknown"))
        self.assertEqual(info["next_check_obligations"],["M"])
        self.assertEqual(info["next_checks"][0]["arguments"],{"app_name":"app"})

    def test_unresolved_named_service_target_supports_only_template_mechanism(self):
        self.named_route()
        self.named_template()
        verdict,info = self.evaluate(PORT)
        self.assertEqual(verdict,dict(B="supported",M="supported",L="unknown",X="unknown"))
        self.assertEqual(info["link_limit"],"named_target_observed_only_at_template_scope")
        self.assertNotIn("bounded_discrimination",info)
        self.assertEqual(info["next_check_obligations"],["L"])
        self.assertEqual(info["next_checks"][0]["arguments"],
                         {"namespace":"demo","resource_type":"endpoints","name":"app"})

    def named_endpoint(self, result, *, name="app", namespace="demo"):
        self.ledger.append(SimpleNamespace(step_id=len(self.ledger.entries)+1,
            action_name="GetResources",
            action_input={"namespace":namespace,"resource_type":"endpoints","name":name},
            observation=result,error=None))

    def test_exact_empty_endpoint_is_availability_not_causation(self):
        self.named_route()
        self.named_template()
        self.named_endpoint("NAME ENDPOINTS AGE\napp <none> 6h3m\n")
        verdict,info=self.evaluate(PORT)
        self.assertEqual(verdict,dict(B="supported",M="supported",L="unknown",X="unknown"))
        self.assertEqual(info["named_route_endpoint_capture"]["state"],"explicit_empty")
        self.assertEqual(info["next_checks"],[])

    def test_endpoint_miss_does_not_support_absence_and_is_not_repeated(self):
        self.named_route()
        self.named_template()
        self.named_endpoint('Error from server (NotFound): endpoints "app" not found')
        verdict,info=self.evaluate(PORT)
        self.assertEqual(verdict["L"],"unknown")
        self.assertEqual(info["named_route_endpoint_capture"]["state"],"unverified")
        self.assertIsNone(info["named_route_endpoint_capture"]["endpoint_ref"])
        self.assertEqual(info["next_checks"],[])

    def test_other_endpoint_row_does_not_claim_target_empty(self):
        self.named_route()
        self.named_template()
        self.named_endpoint("NAME ENDPOINTS AGE\nother <none> 8m\n")
        verdict,info=self.evaluate(PORT)
        self.assertEqual(verdict["L"],"unknown")
        self.assertEqual(info["named_route_endpoint_capture"]["state"],"unverified")

    def test_named_service_target_resolved_by_restartable_sidecar_is_not_mismatch(self):
        self.named_route()
        self.named_template(sidecar=True)
        self.assertEqual(self.evaluate(PORT)[0]["M"],"unknown")
        self.assertEqual(self.evaluate(PORT)[1]["named_target_status"],"template_name_and_protocol_match")

    def test_named_service_target_needs_template_workspace_binding(self):
        self.named_route()
        self.named_template(label="different")
        self.assertEqual(self.evaluate(PORT)[0]["M"],"unknown")
        self.assertEqual(self.evaluate(PORT)[1]["named_target_status"],"template_scope_unverified")

    def test_named_target_template_does_not_replace_owner_binding(self):
        self.named_route(owner=False)
        self.named_template()
        self.assertEqual(self.evaluate(PORT)[0],dict(B="unknown",M="unknown",L="unknown",X="unknown"))

    def test_udp_route_incompatible_with_tcp_ready_probe(self):
        self.append("pods", self.name, self.running)
        self.owners()
        self.service(proto="UDP")
        verdicts, _ = self.evaluate(PROTOCOL)
        self.assertEqual(verdicts, dict(B="supported", M="supported", L="supported", X="unknown"))
        self.assertEqual(self.evaluate(PORT)[0]["M"], "unknown")

    def test_correct_service_port_translation_is_not_failure(self):
        self.append("pods", self.name, self.running)
        self.owners()
        self.service()
        self.assertEqual(self.evaluate(PORT)[0]["M"], "unknown")
        self.assertEqual(self.evaluate(PROTOCOL)[0]["M"], "unknown")

    def test_observed_rival_not_in_draft_blocks_local_uniqueness(self):
        from asrs_snapshot import evaluate_snapshot_candidates
        from asrs_decision import decide
        self.append("pods", self.name, self.running)
        self.owners()
        self.service(selector="application=app", endpoint="")
        original = list(zip(self.ledger.entries, self.ledger.steps))
        for entry, step in original:
            args = dict(entry["args"])
            args["name"] = args["name"].replace("app", "other")
            # Substitute identity values without changing the app label key.
            raw = step.observation.replace("app-rs", "other-rs").replace("Deployment/app", "Deployment/other")
            raw = raw.replace("Name: app\n", "Name: other\n").replace("app=app", "app=other")
            raw = raw.replace("application=app", "application=other").replace("10.0.0.1", "10.0.0.2")
            self.append(args["resource_type"], args["name"], raw)
        proposal = {"root_cause": SELECTOR, "fault_object": "app/app"}
        # The second independent local fault is not in the submitted draft.
        evaluated = evaluate_snapshot_candidates(self.ledger, [proposal], None, {})
        candidates = [candidate for candidate, _ in evaluated]
        decision = decide(candidates, scope="snapshot", proposed=SELECTOR+"@app/app",
                          format_valid=True, remaining_tools=0, remaining_models=0,
                          acceptance_policy="bml_ablation")
        self.assertEqual(decision["decision"], "abstain")
        self.assertEqual(decision["reason"], "multiple_local_bml_candidates")
        self.assertEqual(set(decision["local_bml_candidates"]),
                         {SELECTOR+"@app/app", SELECTOR+"@app/other"})
        self.assertEqual(evaluated[0][1]["candidate_source"], "draft")
        self.assertTrue(all(info["candidate_source"] == "observed" for _, info in evaluated[1:]))

    def test_conflicting_service_cannot_bind(self):
        self.append("pods", self.name, self.running)
        self.owners()
        self.service()
        self.service(selector="different=app", endpoint="")
        self.assertEqual(self.evaluate(SELECTOR)[0]["B"], "conflict")

    def test_image_dns_and_not_found_require_matching_image(self):
        for cause, error in ((DNS, "dial tcp: lookup registry.example.net on 127.0.0.53:53: no such host"),
                             (IMAGE, f'failed to resolve reference "{self.image}": {self.image}: not found')):
            with self.subTest(cause=cause):
                self.setUp()
                self.append("pods", self.name, self.waiting(error))
                self.owners()
                verdicts, _ = self.evaluate(cause, startup=True)
                self.assertEqual(verdicts, dict(B="supported", M="supported", L="supported", X="unknown"))

    def test_displayed_image_failure_class_does_not_refute_other_attempts(self):
        self.append("pods", self.name, self.waiting("dial tcp: lookup registry.example.net on 127.0.0.53:53: no such host"))
        self.owners()
        verdicts, details = self.evaluate(DNS, startup=True)
        self.assertEqual(details["displayed_failure_class"]["class"], DNS)
        self.assertEqual(details["displayed_failure_class"]["refs"], [1,2,3])
        self.assertEqual(verdicts["X"], "unknown")
        self.assertEqual(self.evaluate(IMAGE, startup=True)[0]["M"], "unknown")

    def test_auth_failure_does_not_establish_secret_absence(self):
        raw = self.waiting("failed to authorize: 401 Unauthorized",
            "Warning FailedToRetrieveImagePullSecret 4s kubelet Unable to retrieve some image pull secrets (missing)\n")
        self.append("pods", self.name, raw)
        self.owners()
        verdicts, info = self.evaluate(PULL_SECRET, startup=True)
        self.assertEqual(verdicts, dict(B="supported", M="unknown", L="unknown", X="unknown"))
        self.assertTrue(info["secret_retrieval_warning"])

    def test_secret_warning_template_match_is_not_absence(self):
        self.append("pods", self.name, self.waiting("failed to authorize: 401 Unauthorized",
            "Warning FailedToRetrieveImagePullSecret 4s kubelet Unable to retrieve some image pull secrets (missing)\n"))
        self.owners()
        _, info = self.evaluate(PULL_SECRET, startup=True)
        self.assertEqual(info["next_checks"][0]["tool"], "GetAppYAML")
        self.ledger.append(SimpleNamespace(step_id=4, action_name="GetAppYAML",
            action_input={"app_name": "app"}, observation=(
                "kind: Deployment\nmetadata:\n  name: app\n  namespace: demo\nspec:\n"
                "  template:\n    spec:\n      imagePullSecrets:\n      - name: missing\n"
                f"      containers:\n      - name: main\n        image: {self.image}\n"), error=None))
        verdicts, info = self.evaluate(PULL_SECRET, startup=True)
        self.assertTrue(info["secret_context"]["template_warning_match"])
        self.assertEqual(info["secret_context"]["matched_names"], ["missing"])
        self.assertEqual(info["secret_context"]["absence"], "unverified")
        self.assertEqual(verdicts["M"], "unknown")
        self.ledger.append(SimpleNamespace(step_id=5, action_name="GetResources",
            action_input={"namespace": "demo", "resource_type": "secrets"}, observation="", error=None))
        context=self.evaluate(PULL_SECRET, startup=True)[1]["secret_context"]
        self.assertEqual(context["absence"], "unverified")
        self.assertEqual(context["inventory_status"],"attempted_no_observed_return")
        self.assertEqual(context["inventory_attempt_count"],1)

    def credential_fixture(self, *, error=None, extra="", secret="pull-credential", warning="pull-credential",
                           namespace="demo", present=False, second_reference=False):
        self.setUp()
        error=error or ("failed to authorize: failed to fetch anonymous token: unexpected status "
                        "from GET request to https://registry.example.net/token?scope=pull: 401 Unauthorized")
        raw=self.waiting(error,
            f"Warning FailedToRetrieveImagePullSecret 4s kubelet Unable to retrieve some image pull secrets ({warning})\n"+extra)
        self.append("pods",self.name,raw)
        self.owners()
        additional="      - name: other\n" if second_reference else ""
        self.ledger.append(SimpleNamespace(step_id=4,action_name="GetAppYAML",action_input={"app_name":"app"},
            observation=(f"kind: Deployment\nmetadata:\n  name: app\n  namespace: {namespace}\nspec:\n"
                f"  template:\n    spec:\n      imagePullSecrets:\n      - name: {secret}\n"+additional+
                f"      containers:\n      - name: main\n        image: {self.image}\n"),error=None))
        if present:
            self.ledger.append(SimpleNamespace(step_id=5,action_name="GetResources",
                action_input={"namespace":"demo","resource_type":"secrets"},
                observation=f"NAME TYPE DATA AGE\n{secret} kubernetes.io/dockerconfigjson 1 1d\n",error=None))
        return {"root_cause":PULL_SECRET,"fault_object":"app/app"}

    def test_effective_credential_failure_is_local_not_object_absence(self):
        proposal=self.credential_fixture()
        historical,_=startup_conditions(self.ledger,proposal)
        candidate,info=startup_conditions(self.ledger,proposal,observable=True)
        self.assertEqual(historical.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))
        self.assertEqual(candidate.conditions,dict(B="supported",M="supported",L="supported",X="unknown"))
        self.assertEqual(candidate.mechanism.positive,{1,2,3,4})
        self.assertEqual(info["secret_context"]["absence"],"unverified")
        self.assertIn("secret_object_absence_unverified",info["effective_credential_failure"]["limits"])
        from asrs_snapshot import evaluate_snapshot_candidates
        from asrs_bounded import graded_decide
        rows=evaluate_snapshot_candidates(self.ledger,[proposal],None,{},observable=True)
        gate=graded_decide(rows,proposed=PULL_SECRET+"@app/app",format_valid=True,
                            remaining_tools=0,remaining_models=0,observable=True)
        self.assertEqual(gate["decision"],"accept")
        self.assertEqual(gate["terminal_status"],"resolved_observable_local")
        self.assertEqual(gate["conditions"][PULL_SECRET+"@app/app"]["X"],"unknown")

    def test_credential_path_rejects_ambiguous_and_foreign_observations(self):
        dns=f'Warning Failed 1s kubelet Failed to pull image "{self.image}": lookup registry.example.net: no such host\n'
        foreign="failed to authorize: failed to fetch anonymous token: unexpected status from GET request to https://other.example.net/token: 401 Unauthorized"
        for options in ({"error":"failed to authorize: 401 Unauthorized"},{"error":foreign},
                        {"warning":"other"},{"namespace":"foreign"},{"present":True},
                        {"second_reference":True},{"extra":dns}):
            with self.subTest(options=options):
                proposal=self.credential_fixture(**options)
                candidate,info=startup_conditions(self.ledger,proposal,observable=True)
                self.assertEqual(candidate.conditions["M"],"unknown")
                self.assertEqual(candidate.conditions["L"],"unknown")
                self.assertNotIn("effective_credential_failure",info)

    def test_ambiguous_pull_errors_block_linkage(self):
        raw = self.waiting("dial tcp: lookup registry.example.net on 127.0.0.53:53: no such host",
            f'Warning Failed 1s kubelet Failed to pull image "{self.image}": failed to authorize\n')
        self.append("pods", self.name, raw)
        self.owners()
        verdicts, _ = self.evaluate(DNS, startup=True)
        self.assertEqual(verdicts["M"], "supported")
        self.assertEqual(verdicts["L"], "unknown")
        self.assertEqual(image_failure(raw.replace("Status: Pending", "Status: Running"))[0], set())


if __name__ == "__main__":
    unittest.main()
