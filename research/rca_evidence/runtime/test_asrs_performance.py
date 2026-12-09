import json
import unittest
from types import SimpleNamespace

from asrs_performance import alert_rows, performance_conditions, performance_proposals


class PerformanceTest(unittest.TestCase):
    def sample(self):
        return {"status": "has_anomalies", "alert_count": 2, "alerts": [
            {"type": "Service", "name": "app", "time_range": "2025-12-25 23:59:00 ~ 2025-12-26 00:01:00",
             "status": "ABNORMAL", "evidence": ["RESOURCE_SATURATION [cpu_cfs] | Val: 0.824s (Throttled)",
                                               "LATENCY_DEGRADATION [Slow Response] | increased",
                                               "TRAFFIC_ANOMALY [Network Drop] | decreased"]},
            {"type": "Node", "name": "worker-01", "time_range": "2025-12-25 23:59:00 ~ 2025-12-26 00:01:00",
             "status": "ABNORMAL", "evidence": ["NETWORK_QUALITY_DEGRADED [TCP Retransmission] | increased"]}]}

    def ledger(self, *records):
        return SimpleNamespace(entries=[{"step": i, "tool": "GetAlerts", "args": {}, "status": "observed"}
                                       for i in range(1, len(records)+1)],
                               steps=[SimpleNamespace(observation=json.dumps(r)) for r in records])

    def test_categories_are_not_causal_evidence(self):
        ledger = self.ledger(self.sample())
        proposals = performance_proposals(ledger)
        self.assertEqual(len(proposals), 4)
        for proposal in proposals:
            candidate, info = performance_conditions(ledger, proposal)
            self.assertTrue(all(v == "unknown" for v in candidate.conditions.values()))
            row = info["performance_context"]["rows"][0]
            self.assertEqual(row["target"], proposal["fault_object"])
            self.assertEqual(row["timezone"], "unspecified")
            self.assertNotIn("packet_loss_rate", row["categories"])

    def test_invalid_alert_counts_and_windows(self):
        sample = self.sample()
        self.assertIsNone(alert_rows("{}"))
        self.assertIsNone(alert_rows(json.dumps(sample | {"alert_count": 1})))
        sample["alerts"][0]["time_range"] = "2025-12-26 00:01:00 ~ 2025-12-25 23:59:00"
        self.assertIsNone(alert_rows(json.dumps(sample)))

    def test_conflicting_aggregate_readings(self):
        other = self.sample()
        other["alerts"][0]["evidence"] = ["THROUGHPUT_DROP [RPS] | dropped"]
        candidate, _ = performance_conditions(self.ledger(self.sample(), other),
            {"root_cause": "pod_cpu_overload", "fault_object": "app/app"})
        self.assertEqual(candidate.binding.verdict, "conflict")
        self.assertEqual(candidate.binding.source_conflicts, {1, 2})

    def test_native_dict_string_decoding_preserves_causal_boundary(self):
        ledger=self.ledger(self.sample())
        ledger.steps[0].observation=str(self.sample())
        self.assertEqual(alert_rows(str(self.sample())),alert_rows(json.dumps(self.sample())))
        candidate,info=performance_conditions(ledger,{"root_cause":"pod_cpu_overload","fault_object":"app/app"})
        self.assertEqual(info["performance_context"]["source_reason"],"parsed_aggregate")
        self.assertEqual(len(info["performance_context"]["rows"]),1)
        self.assertTrue(all(v=="unknown" for v in candidate.conditions.values()))

    def test_source_reasons_and_invalid_returns(self):
        proposal={"root_cause":"pod_cpu_overload","fault_object":"app/app"}
        for ledger,reason in ((self.ledger(),"not_requested"),(self.ledger({}),"unsupported_or_malformed_return")):
            _,info=performance_conditions(ledger,proposal)
            self.assertEqual(info["performance_context"]["source_reason"],reason)
        ledger=self.ledger(self.sample())
        ledger.entries[0]["status"]="unknown"
        _,info=performance_conditions(ledger,proposal)
        self.assertEqual(info["performance_context"]["source_reason"],"attempted_no_observed_return")
        self.assertIsNone(alert_rows("__import__('os').system('bad')"))



    def numeric_sample(self):
        sample = self.sample()
        sample["alerts"][0]["evidence"] = [
            "RESOURCE_SATURATION [cpu_cfs] | Val: 0.824s (Throttled)",
            "RESOURCE_SATURATION [cpu core] | Normal=0.03 cores -> Current=0.16 cores (+375.0%)",
            "LATENCY_DEGRADATION [Slow Response] | app-p95latency: Normal=4.85ms -> Current=70.04ms (+1343.0%)"]
        return sample

    def test_numeric_mechanism_is_context_not_causal_promotion(self):
        ledger = self.ledger(self.numeric_sample())
        proposal = {"root_cause":"pod_cpu_overload","fault_object":"app/app"}
        candidate, info = performance_conditions(ledger,proposal,observable=True)
        signal = info["mechanism_indication"]
        self.assertEqual(signal["refs"],[1])
        self.assertEqual(signal["current_cores"],"0.16")
        self.assertEqual(signal["latency_increases"][0]["current_ms"],"70.04")
        self.assertEqual(info["next_checks"][0]["tool"],"GetAppYAML")
        self.assertTrue(all(v=="unknown" for v in candidate.conditions.values()))
        self.assertNotIn("mechanism_indication",performance_conditions(ledger,proposal)[1])

    def test_scoped_valid_alert_can_anchor_identity_read_despite_foreign_invalid_row(self):
        from evidence_ledger import EvidenceLedger
        from test_asrs_code_defect import add, manifest
        sample=self.numeric_sample()
        sample["alerts"][1]["time_range"]="invalid"
        self.assertIsNone(alert_rows(json.dumps(sample)))
        ledger=EvidenceLedger("demo")
        add(ledger,"GetAlerts",{},json.dumps(sample))
        for cause in ("pod_cpu_overload","pod_network_delay"):
            proposal={"root_cause":cause,"fault_object":"app/app"}
            c,i=performance_conditions(ledger,proposal,observable=True)
            self.assertTrue(all(v=="unknown" for v in c.conditions.values()))
            self.assertEqual(i["next_check_obligations"],["B"])
            self.assertEqual({o["tool"] for o in i["next_checks"]},{"GetAppYAML","DescribeResource"})
            self.assertTrue(all(o["basis"]==1 for o in i["next_checks"]))
            if cause=="pod_cpu_overload":
                self.assertEqual(i["mechanism_indication"]["refs"],[1])
                self.assertEqual(i["mechanism_indication"]["scoped_alert_limits"]["unvalidated_unrelated_rows"],1)
            else:
                self.assertNotIn("mechanism_indication",i)
            foreign,_=performance_conditions(ledger,proposal|{"fault_object":"app/other"},observable=True)
            self.assertEqual(foreign.binding.verdict,"unknown")
        add(ledger,"GetAppYAML",{"app_name":"app"},manifest("app","demo"))
        c,i=performance_conditions(ledger,{"root_cause":"pod_cpu_overload","fault_object":"app/app"},observable=True)
        self.assertEqual(c.binding.positive,{1,2})
        self.assertEqual([c.conditions[k] for k in "MLX"],["unknown"]*3)
        self.assertIn("mechanism_indication",i)
        self.assertEqual(i["performance_context"]["source_reason"],"parsed_scoped_aggregate")
        self.assertEqual(performance_proposals(ledger),[])
        self.assertEqual({p["fault_object"] for p in performance_proposals(ledger,observable=True)},{"app/app"})

    def test_scoped_positive_parser_rejects_ambiguous_and_same_target_invalid_rows(self):
        from asrs_performance import performance_context
        for kind in ("same_target","ambiguous","bad_count","duplicate_window"):
            sample=self.numeric_sample()
            if kind=="same_target":
                sample["alerts"][1].update(type="Service",name="app",time_range="invalid")
            elif kind=="ambiguous":
                sample["alerts"][1].pop("name")
            elif kind=="bad_count":
                sample["alert_count"]=3
            else:
                sample["alerts"][1]=dict(sample["alerts"][0])
            ledger=self.ledger(sample)
            c,i=performance_conditions(ledger,{"root_cause":"pod_cpu_overload","fault_object":"app/app"},observable=True)
            self.assertNotIn("mechanism_indication",i)
            self.assertTrue(all(v=="unknown" for v in c.conditions.values()))
            if kind!="duplicate_window":
                self.assertEqual(performance_context(ledger,observable=True)["rows"],[])

    def test_binding_is_independent_of_selected_performance_mechanism(self):
        from evidence_ledger import EvidenceLedger
        ledger=EvidenceLedger("demo")
        ledger.append(SimpleNamespace(step_id=1,action_name="GetAlerts",action_input={},
            observation=json.dumps(self.sample()),error=None))
        ledger.append(SimpleNamespace(step_id=2,action_name="DescribeResource",
            action_input={"namespace":"demo","resource_type":"deployments","name":"app"},
            observation="Name: app\nNamespace: demo\nSelector: app=app\nReplicas: 1 desired | 1 updated | 1 total | 1 available | 0 unavailable\n",error=None))
        for cause in ("pod_network_delay","pod_cpu_overload"):
            c,i=performance_conditions(ledger,{"root_cause":cause,"fault_object":"app/app"},observable=True)
            self.assertEqual(c.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))
            self.assertEqual(c.binding.positive,{1,2})
            self.assertNotIn("mechanism_indication",i)
        c,_=performance_conditions(ledger,{"root_cause":"pod_network_delay","fault_object":"app/foreign"},observable=True)
        self.assertEqual(c.conditions["B"],"unknown")

    def test_numeric_direction_unit_and_target_are_checked(self):
        for idx, before, after in ((0,"0.824s","0.824ms"),(0,"0.824s","0s"),
                                  (1,"0.16 cores","0.02 cores")):
            sample=self.numeric_sample()
            sample["alerts"][0]["evidence"][idx]=sample["alerts"][0]["evidence"][idx].replace(before,after)
            self.assertNotIn("cpu_signal",alert_rows(json.dumps(sample))[0])
        sample=self.numeric_sample()
        sample["alerts"][0]["evidence"][2]=sample["alerts"][0]["evidence"][2].replace("app-p95","other-p95")
        self.assertEqual(alert_rows(json.dumps(sample))[0]["cpu_signal"]["latency_increases"],[])
        sample=self.numeric_sample()
        sample["alerts"][0]["evidence"].append(sample["alerts"][0]["evidence"][0])
        self.assertNotIn("cpu_signal",alert_rows(json.dumps(sample))[0])

    def test_configuration_context_does_not_turn_coobservation_into_cause(self):
        from evidence_ledger import EvidenceLedger
        ledger=EvidenceLedger("demo")
        def append(step,tool,args,raw):
            ledger.append(SimpleNamespace(step_id=step,action_name=tool,action_input=args,
                                          observation=raw,error=None))
        append(1,"GetAlerts",{},json.dumps(self.numeric_sample()))
        append(2,"GetAppYAML",{"app_name":"app"},
               "kind: Deployment\nmetadata:\n  name: app\n  namespace: demo\nspec:\n  template:\n    spec:\n      containers:\n      - name: main\n        resources:\n          limits:\n            cpu: 200m\n")
        candidate,info=performance_conditions(ledger,{"root_cause":"pod_cpu_overload","fault_object":"app/app"},observable=True)
        self.assertEqual(info["cpu_configuration_context"]["refs"],[2])
        self.assertTrue(info["cpu_configuration_context"]["positive_limits"])
        self.assertEqual(info["next_checks"],[])
        self.assertEqual(candidate.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))
        self.assertEqual(candidate.binding.positive,{1,2})
        self.assertEqual(info["performance_object_binding"]["scope"],
                         "application_identity_not_individual_pod_metric_attribution")
        old,_=performance_conditions(ledger,{"root_cause":"pod_cpu_overload","fault_object":"app/app"})
        self.assertTrue(all(v=="unknown" for v in old.conditions.values()))
        # Same-named deployment in a different namespace must not bind.
        foreign=EvidenceLedger("other")
        for step in ledger.steps:
            foreign.append(step)
        other,_=performance_conditions(foreign,{"root_cause":"pod_cpu_overload","fault_object":"app/app"},observable=True)
        self.assertEqual(other.binding.verdict,"unknown")



    def test_alternative_description_binds_identity_without_requesting_yaml(self):
        from evidence_ledger import EvidenceLedger
        ledger=EvidenceLedger("demo")
        ledger.append(SimpleNamespace(step_id=1,action_name="GetAlerts",action_input={},
                                     observation=json.dumps(self.numeric_sample()),error=None))
        proposal={"root_cause":"pod_cpu_overload","fault_object":"app/app"}
        _,info=performance_conditions(ledger,proposal,observable=True)
        self.assertEqual(info["next_check_obligations"],["B"])
        self.assertEqual([batch[0]["tool"] for batch in info["advisor_read_alternatives"]],
                         ["GetAppYAML","DescribeResource"])
        desc=("Name: app\nNamespace: demo\nSelector: app=app\n"
              "Replicas: 1 desired | 1 updated | 1 total | 1 available | 0 unavailable\n")
        ledger.append(SimpleNamespace(step_id=2,action_name="DescribeResource",
            action_input={"resource_type":"deployment","name":"app","namespace":"demo"},observation=desc,error=None))
        c,info=performance_conditions(ledger,proposal,observable=True)
        self.assertEqual(c.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))
        self.assertEqual(info["performance_object_binding"]["paths"],["deployment_description"])
        self.assertEqual(info["next_checks"],[])
        self.assertNotIn("cpu_configuration_context",info)

    def test_description_identity_rejects_foreign_or_untyped_response(self):
        from evidence_ledger import EvidenceLedger
        proposal={"root_cause":"pod_cpu_overload","fault_object":"app/app"}
        desc=("Name: app\nNamespace: demo\nSelector: app=app\n"
              "Replicas: 1 desired | 1 updated | 1 total | 1 available | 0 unavailable\n")
        for raw in (desc.replace("Namespace: demo","Namespace: other"),
                    desc.replace("Name: app","Name: other"),"Name: app\nNamespace: demo\n",
                    desc+"Name: other\n"):
            ledger=EvidenceLedger("demo")
            ledger.append(SimpleNamespace(step_id=1,action_name="GetAlerts",action_input={},
                observation=json.dumps(self.numeric_sample()),error=None))
            ledger.append(SimpleNamespace(step_id=2,action_name="DescribeResource",
                action_input={"resource_type":"deployments","name":"app","namespace":"demo"},observation=raw,error=None))
            candidate,info=performance_conditions(ledger,proposal,observable=True)
            self.assertEqual(candidate.binding.verdict,"unknown")
            self.assertEqual([row["tool"] for row in info["next_checks"]],["GetAppYAML"])

    def test_identity_alternative_cannot_hide_conflicting_source(self):
        from evidence_ledger import EvidenceLedger
        ledger=EvidenceLedger("demo")
        def add(tool,args,raw):
            ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_name=tool,
                action_input=args,observation=raw,error=None))
        add("GetAlerts",{},json.dumps(self.numeric_sample()))
        add("GetAppYAML",{"app_name":"app"},
            "kind: Deployment\nmetadata:\n  name: app\n  namespace: demo\nspec: {}\n")
        desc=("Name: app\nNamespace: demo\nSelector: app=app\n"
              "Replicas: 1 desired | 1 updated | 1 total | 1 available | 0 unavailable\n")
        args={"resource_type":"deployments","name":"app","namespace":"demo"}
        add("DescribeResource",args,desc)
        add("DescribeResource",args,desc.replace("Selector: app=app","Selector: app=other"))
        c,info=performance_conditions(ledger,{"root_cause":"pod_cpu_overload","fault_object":"app/app"},observable=True)
        self.assertEqual(c.binding.verdict,"conflict")
        self.assertEqual(c.binding.source_conflicts,{3,4})
        self.assertEqual(info["next_checks"],[])
        self.assertEqual(info["native_condition_limits"],{"M":"no_validated_native_path","L":"no_validated_native_path"})

    def test_equivalent_native_alert_encodings_have_same_semantics(self):
        first = self.numeric_sample()
        second = self.numeric_sample()
        second["alerts"][0]["evidence"] = [
            "RESOURCE_SATURATION [cpu_cfs] | Val=0.824s throttled",
            "RESOURCE_SATURATION [cpu] | Normal=0.03 cores -> Current=0.16 cores (+375.0%)",
            "LATENCY_DEGRADATION [Slow Response] | p95latency: Normal=4.85ms -> Current=70.04ms (+1343.0%) | Peak=80.0ms"]
        a,b = [alert_rows(json.dumps(x))[0] for x in (first,second)]
        self.assertEqual(a,b)
        for sample in (first,second):
            c,info=performance_conditions(self.ledger(sample),
                {"root_cause":"pod_cpu_overload","fault_object":"app/app"},observable=True)
            self.assertTrue(all(v=="unknown" for v in c.conditions.values()))
            self.assertIn("mechanism_indication",info)

    def test_unprefixed_latency_still_rejects_foreign_duplicate_and_malformed_metrics(self):
        for suffix in ("other-p95latency: Normal=4.85ms -> Current=70.04ms (+1343.0%)",
                       "p95latency: Normal=4.85ms -> Current=70.04ms (+1343.0%) | Peak=2ms",
                       "Peak=80ms | p95latency: Normal=4.85ms -> Current=70.04ms (+1343.0%)",
                       "p95latency: Normal=4.85ms -> Current=70.04ms (+1343.0%) | p95latency: Normal=4.85ms -> Current=80ms (+1550.0%)"):
            sample=self.numeric_sample()
            sample["alerts"][0]["evidence"][2]="LATENCY_DEGRADATION [Slow Response] | "+suffix
            self.assertEqual(alert_rows(json.dumps(sample))[0]["cpu_signal"]["latency_increases"],[])
        sample=self.numeric_sample()
        sample["alerts"][0]["evidence"].append(
            "RESOURCE_SATURATION [cpu] | Normal=0.03 cores -> Current=0.16 cores (+375.0%)")
        self.assertNotIn("cpu_signal",alert_rows(json.dumps(sample))[0])


if __name__ == "__main__":
    unittest.main()
