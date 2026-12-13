"""Semantic input acquisition is not causal proof or stop control."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from cdea_actions import Check
from native_semantic_acquisition import semantic_input_choices,prefer_semantic_inputs


def candidate(**conditions):
    return SimpleNamespace(scope="snapshot",conditions=dict(B="supported",M="unknown",L="unknown",X="unknown")|conditions)


class SemanticAcquisitionTest(unittest.TestCase):
    def setUp(self):
        self.offers=[{"tool":"GetSourceCode","arguments":{"app_name":"example","file_path":p},"basis":1}
                     for p in ("main.py","helper.py")]
        self.checks=[Check("validator_read",o["tool"],o["arguments"]) for o in self.offers]
        self.admitted={c.signature:(c,{1}) for c in self.checks}
        self.evaluated=[(candidate(),{"semantic_source_checks":self.offers})]

    def test_joint_batch_has_no_condition_or_decision_credit(self):
        with patch("native_semantic_acquisition.admit_read_batch",return_value=(self.admitted,False)):
            plan=semantic_input_choices(self.evaluated,None,None,2)
        group=frozenset(self.admitted)
        self.assertEqual(len(plan[1]),2)
        for check in plan[1]:
            self.assertEqual(check.read_groups,((group,group),))
            self.assertEqual(check.evidence_refs,(1,))
            self.assertEqual(check.role,"semantic_comparison_input")
            self.assertFalse(check.condition_groups or check.decision_groups or check.competition_groups)

    def test_rejected_incomplete_batch_is_not_shortcut(self):
        with patch("native_semantic_acquisition.admit_read_batch",return_value=(self.admitted,True)):
            self.assertIsNone(semantic_input_choices(self.evaluated,None,None,2))
        with patch("native_semantic_acquisition.admit_read_batch",return_value=(self.admitted,False)):
            self.assertEqual(semantic_input_choices(self.evaluated,None,None,1),semantic_input_choices(self.evaluated,None,None,2))

    def test_bound_consistent_candidate_required(self):
        for change in ({"B":"unknown"},{"M":"refuted"},{"L":"conflict"},{"X":"refuted"}):
            with patch("native_semantic_acquisition.admit_read_batch") as admission:
                self.assertIsNone(semantic_input_choices([(candidate(**change),{"semantic_source_checks":self.offers})],None,None,2))
                admission.assert_not_called()

    def test_preserve_declared_native_tests_and_prefer_semantic_to_speculation(self):
        g=frozenset({"test"})
        direct=Check("validator_read","DescribeResource",{},condition_groups=((g,g,"M"),))
        discovery=Check("performance_workload_discovery","DescribeResource",{})
        typed=("direct",[direct],[1])
        speculative=("discovery",[discovery],[1])
        with patch("native_semantic_acquisition.admit_read_batch",return_value=(self.admitted,False)):
            self.assertIs(prefer_semantic_inputs(typed,self.evaluated,None,None,2),typed)
            self.assertEqual(prefer_semantic_inputs(speculative,self.evaluated,None,None,2)[1][0].role,
                             "semantic_comparison_input")
            self.assertIs(prefer_semantic_inputs(speculative,[],None,None,2),speculative)


class EvidenceIndexTest(unittest.TestCase):
    def test_scoped_typed_effect_and_partial_source_without_causal_claim(self):
        import json
        from evidence_ledger import EvidenceLedger
        from test_asrs_code_defect import add,listing,manifest
        from native_semantic_acquisition import evidence_index,evidence_index_prompt
        ledger=EvidenceLedger("boutique")
        self.assertIsNone(evidence_index(ledger))
        add(ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        add(ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        add(ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package demo")
        metric="FILESYSTEM_WRITE_SURGE [fs_write_bytes] | Normal=0.00B/s -> Current=130908.56B/s (New Spike) | Peak=365007.86B/s"
        alert={"status":"has_anomalies","alert_count":1,"alerts":[
            {"type":"Service","name":"demo","status":"ABNORMAL",
             "time_range":"2025-12-25 23:59:00 ~ 2025-12-26 00:01:00","evidence":[metric]}]}
        add(ledger,"GetAlerts",{},json.dumps(alert))
        index=evidence_index(ledger)
        row,=index["applications"]
        self.assertEqual(row["object_binding"],"supported")
        self.assertEqual(row["source_status"],"partial_listed_sources_observed")
        self.assertEqual(row["observed_files"],1)
        self.assertEqual(row["positive_effects"],[{"ref":4,"tool":"GetAlerts",
            "compatible_code_causes":["code_excessive_file_writes"],
            "scope":"typed_effect_compatibility_not_cause_proof"}])
        text=evidence_index_prompt(ledger)
        self.assertIn("not a proposed root cause",text)
        self.assertNotIn(metric,text)
        self.assertEqual(len(ledger.entries),4)
        # The conflict remains visible rather than selecting one of two
        # returns. No hypothetical absence/refutation is manufactured.
        add(ledger,"GetAlerts",{},json.dumps(alert|{"alerts":[],"alert_count":0}))
        row,=evidence_index(ledger)["applications"]
        self.assertEqual(row["effect_status"],"conflicting_effect_observations")
        self.assertEqual(row["positive_effects"],[])

    def test_listing_without_identity_or_effect_does_not_create_support(self):
        from evidence_ledger import EvidenceLedger
        from test_asrs_code_defect import add,listing
        from native_semantic_acquisition import evidence_index
        ledger=EvidenceLedger("boutique")
        add(ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        row,=evidence_index(ledger)["applications"]
        self.assertEqual(row["object_binding"],"unknown")
        self.assertEqual(row["observed_files"],0)
        self.assertEqual(row["positive_effects"],[])


class EffectChannelTest(unittest.TestCase):
    def complete_oom_source(self,complete=True):
        from evidence_ledger import EvidenceLedger
        from test_asrs_code_defect import add,listing
        ledger=EvidenceLedger("boutique")
        pod=("Name: demo-123\nNamespace: boutique\nLabels: app=demo\n"
             "Status: Running\nControlled By: ReplicaSet/demo-123\n"
             "Containers:\n  main:\n    Last State: Terminated\n      Reason: OOMKilled\n")
        add(ledger,"DescribeResource",{"resource_type":"pods","namespace":"boutique","name":"demo-123"},pod)
        add(ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        add(ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package demo")
        if complete:
            add(ledger,"GetSourceCode",{"app_name":"demo","file_path":"helper.go"},"package demo")
        return ledger

    def test_only_complete_bound_oom_source_admits_one_metric_channel(self):
        from advisor_plan import admit_read_batch
        from native_semantic_acquisition import scoped_effect_inquiries,semantic_input_choices
        ledger=self.complete_oom_source()
        offers=scoped_effect_inquiries(ledger)
        self.assertEqual(len(offers),1)
        self.assertEqual(offers[0][0]["tool"],"GetAlerts")
        self.assertEqual(offers[0][0]["basis"],1)
        registry={"GetAlerts":SimpleNamespace(args_schema=None)}
        self.assertTrue(admit_read_batch(offers[0],ledger,registry)[0])
        plan=semantic_input_choices([],ledger,registry,1,scoped_source_offers=offers)
        check,=plan[1]
        self.assertEqual(check.role,"semantic_comparison_input")
        self.assertFalse(check.condition_groups or check.decision_groups or check.competition_groups)
        self.assertIsNone(semantic_input_choices([],ledger,{},1,scoped_source_offers=offers))
        self.assertIsNotNone(semantic_input_choices([],ledger,registry,0,scoped_source_offers=offers))
        self.assertEqual(scoped_effect_inquiries(self.complete_oom_source(False)),[])

    def test_early_effect_requires_admitted_source_batch_not_extra_budget(self):
        from native_semantic_acquisition import early_effect_input,semantic_input_choices
        from asrs_code_defect import oom_source_inquiries
        from test_asrs_code_defect import add
        ledger=self.complete_oom_source(False)
        from pydantic import BaseModel
        class AppArgs(BaseModel):
            app_name:str
        class SourceArgs(AppArgs):
            file_path:str
        registry={"GetSourceCode":SimpleNamespace(args_schema=SourceArgs),
                  "ListCodeFiles":SimpleNamespace(args_schema=AppArgs),
                  "GetAlerts":SimpleNamespace(args_schema=None)}
        source=semantic_input_choices([],ledger,registry,2,scoped_source_offers=oom_source_inquiries(ledger))
        self.assertIsNotNone(source)
        self.assertEqual({c.tool for c in source[1]},{"GetSourceCode"})
        early=early_effect_input(source,ledger,registry,2)
        self.assertIsNotNone(early)
        self.assertEqual([c.tool for c in early[1]],["GetAlerts"])
        self.assertEqual(early_effect_input(source,ledger,registry,1),early)
        self.assertIsNone(early_effect_input(source,ledger,{},2))
        self.assertIsNone(early_effect_input(None,ledger,registry,2))
        from dataclasses import replace
        self.assertIsNone(early_effect_input((source[0],[replace(c,role="component_discovery") for c in source[1]],source[2]),ledger,registry,2))
        add(ledger,"GetAlerts",{},"unavailable",error="failed")
        self.assertIsNone(early_effect_input(source,ledger,registry,2))

    def test_early_effect_does_not_override_existing_specific_runtime_input(self):
        import json
        from native_semantic_acquisition import early_effect_input,semantic_input_choices
        from asrs_code_defect import oom_source_inquiries
        from test_asrs_code_defect import add
        ledger=self.complete_oom_source(False)
        from pydantic import BaseModel
        class AppArgs(BaseModel):
            app_name:str
        class SourceArgs(AppArgs):
            file_path:str
        registry={"GetSourceCode":SimpleNamespace(args_schema=SourceArgs),
                  "ListCodeFiles":SimpleNamespace(args_schema=AppArgs),
                  "GetAlerts":SimpleNamespace(args_schema=None)}
        add(ledger,"GetErrorLogs",{"namespace":"boutique","service_name":"demo"},
            json.dumps({"total_log_count":2,"total_errors":1,
                        "patterns":[{"count":1,"sample":"request failed"}]}))
        source=semantic_input_choices([],ledger,registry,2,scoped_source_offers=oom_source_inquiries(ledger))
        self.assertIsNotNone(source)
        self.assertIsNone(early_effect_input(source,ledger,registry,2))

    def test_resume_bound_source_only_after_revalidating_current_batch(self):
        from native_semantic_acquisition import resume_bound_source
        from test_asrs_code_defect import add
        from pydantic import BaseModel
        class SourceArgs(BaseModel):
            app_name:str
            file_path:str
        registry={"GetSourceCode":SimpleNamespace(args_schema=SourceArgs)}
        ledger=self.complete_oom_source(False)
        add(ledger,"GetAlerts",{},"No active metric anomalies detected at this time.")
        group=frozenset({"identity"})
        identity=Check("validator_read","DescribeResource",{},condition_groups=((group,group,"B"),))
        material=Check("validator_read","DescribeResource",{},condition_groups=((group,group,"M"),))
        resumed=resume_bound_source(("identity",[identity],[1]),ledger,registry,1,"demo")
        self.assertIsNotNone(resumed)
        self.assertEqual([c.arguments["file_path"] for c in resumed[1]],["helper.go"])
        self.assertIsNone(resume_bound_source(("mechanism",[material],[1]),ledger,registry,1,"demo"))
        self.assertEqual(resume_bound_source(None,ledger,registry,0,"demo"),resumed)
        self.assertIsNone(resume_bound_source(None,ledger,registry,1,"other"))
        add(ledger,"GetSourceCode",{"app_name":"demo","file_path":"helper.go"},"package demo")
        self.assertIsNone(resume_bound_source(None,ledger,registry,1,"demo"))

    def test_no_repeat_after_attempt_or_when_additional_effect_already_present(self):
        import json
        from test_asrs_code_defect import add
        from native_semantic_acquisition import scoped_effect_inquiries
        ledger=self.complete_oom_source()
        add(ledger,"GetAlerts",{},"unavailable",error="failed")
        self.assertEqual(scoped_effect_inquiries(ledger),[])
        ledger=self.complete_oom_source()
        add(ledger,"GetErrorLogs",{"namespace":"boutique","service_name":"demo"},
            json.dumps({"total_log_count":2,"total_errors":1,
                        "patterns":[{"count":1,"sample":"request failed"}]}))
        self.assertEqual(scoped_effect_inquiries(ledger),[])

    def test_conflicting_source_or_identity_never_triggers_effect_read(self):
        from test_asrs_code_defect import add
        from native_semantic_acquisition import scoped_effect_inquiries
        ledger=self.complete_oom_source()
        add(ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"different")
        self.assertEqual(scoped_effect_inquiries(ledger),[])
        ledger=self.complete_oom_source()
        args=ledger.entries[0]["args"]
        add(ledger,"DescribeResource",args,ledger.raw(1).replace("OOMKilled","Completed"))
        self.assertEqual(scoped_effect_inquiries(ledger),[])


class ObservedSignalIndexTest(unittest.TestCase):
    def ledger(self):
        from evidence_ledger import EvidenceLedger
        return EvidenceLedger("demo")

    def alert(self, ledger, rows):
        import json
        from test_asrs_code_defect import add
        add(ledger,"GetAlerts",{},json.dumps({"status":"has_anomalies",
            "alert_count":len(rows),"alerts":rows}))

    def row(self, name, evidence, kind="Service"):
        return {"type":kind,"name":name,"status":"ABNORMAL",
                "time_range":"2025-12-25 23:59:00 ~ 2025-12-26 00:01:00",
                "evidence":evidence}

    def test_quantitative_signal_without_source_listing_or_causal_promotion(self):
        from native_semantic_acquisition import observed_signal_index,evidence_index_prompt,evidence_index
        ledger=self.ledger()
        self.alert(ledger,[self.row("demo",[
            "RESOURCE_SATURATION [cpu_cfs] | Val: 5.50s (Throttled)",
            "RESOURCE_SATURATION [cpu core] | Normal=0.20 cores -> Current=0.80 cores (+300%)",
            "LATENCY_DEGRADATION [Slow Response] | p99latency: Normal=10ms -> Current=40ms (+300%)"])])
        self.assertIsNone(evidence_index(ledger))
        index=observed_signal_index(ledger)
        row,=index["rows"]
        self.assertEqual(row["target"],"app/demo")
        self.assertEqual(row["ref"],1)
        self.assertEqual(row["baseline_comparison"],"validated_aggregate_baseline_current")
        self.assertEqual(row["timezone"],"unspecified")
        self.assertEqual(row["quantitative_observation"]["normal_cores"],"0.20")
        self.assertEqual(row["quantitative_observation"]["current_cores"],"0.80")
        self.assertEqual(row["quantitative_observation"]["latency_increases"][0]["current_ms"],"40")
        self.assertEqual(index["scope"],"aggregate_observations_not_causal_proof")
        self.assertIn("not verified causes",evidence_index_prompt(ledger))
        self.assertNotIn("pod_cpu_overload",evidence_index_prompt(ledger))
        self.assertEqual(len(ledger.entries),1)

    def test_multiple_categories_and_windows_remain_distinct(self):
        from native_semantic_acquisition import observed_signal_index
        ledger=self.ledger()
        a=self.row("demo",["NETWORK_QUALITY_DEGRADED [TCP Retransmission] | observed"])
        b=self.row("node-x",["TRAFFIC_ANOMALY [Network Drop] | observed"],"Node")
        b["time_range"]="2025-12-26 01:00:00 ~ 2025-12-26 01:02:00"
        self.alert(ledger,[a,b])
        first,second=observed_signal_index(ledger)["rows"]
        self.assertEqual(first["categories"],["tcp_retransmission"])
        self.assertEqual(second["categories"],["traffic_rate_drop"])
        self.assertNotEqual(first["window"],second["window"])
        self.assertEqual(second["target"],"node/node-x")
        self.assertNotIn("quantitative_observation",first)

    def test_all_validated_scopes_preserved_beyond_previous_index_limit(self):
        from native_semantic_acquisition import observed_signal_index,observed_signal_prompt
        ledger=self.ledger()
        rows=[self.row("svc-"+str(i),["THROUGHPUT_DROP [RPS] | observed"]) for i in range(12)]
        rows.append(self.row("node-x",["NETWORK_QUALITY_DEGRADED [TCP Retransmission] | observed"],"Node"))
        self.alert(ledger,rows)
        index=observed_signal_index(ledger)
        self.assertEqual(len(index["rows"]),13)
        self.assertEqual(index["additional_rows"],0)
        self.assertEqual(index["rows"][-1]["target"],"node/node-x")
        self.assertIn("Traffic volume/rate decline is not measured packet loss",observed_signal_prompt(ledger))
        self.assertIn("TCP retransmission is not a direct packet-loss",observed_signal_prompt(ledger))

    def test_conflicting_receipts_withhold_positive_values(self):
        from native_semantic_acquisition import observed_signal_index
        ledger=self.ledger()
        self.alert(ledger,[self.row("demo",["LATENCY_DEGRADATION [Slow Response] | observed"])])
        self.alert(ledger,[self.row("demo",["TRAFFIC_ANOMALY [Network Drop] | observed"])])
        index=observed_signal_index(ledger)
        self.assertEqual(index["status"],"conflicting_observations")
        self.assertEqual(index["conflict_refs"],[1,2])
        self.assertEqual(index["baseline_comparison"],"unknown")
        self.assertEqual(index["rows"],[])

    def test_unavailable_or_malformed_is_not_negative_evidence(self):
        from native_semantic_acquisition import observed_signal_index,observed_signal_prompt
        from test_asrs_code_defect import add
        ledger=self.ledger()
        self.assertIsNone(observed_signal_index(ledger))
        add(ledger,"GetAlerts",{},"unavailable",error="failed")
        self.assertEqual(observed_signal_prompt(ledger),"")
        ledger=self.ledger()
        add(ledger,"GetAlerts",{},"unparseable")
        self.assertIsNone(observed_signal_index(ledger))

    def test_node_baseline_is_scoped_and_never_merged(self):
        from native_semantic_acquisition import observed_signal_index
        ledger=self.ledger()
        metric="NETWORK_QUALITY_DEGRADED [TCP Retransmission] | Normal=0.10retrans -> Current=1.20retrans"
        row=self.row("node-x",[metric],"Node")
        other=dict(row,time_range="2025-12-26 03:00:00 ~ 2025-12-26 03:02:00",
                   evidence=[metric.replace("1.20","9.00")])
        malformed=self.row("node-y",[metric.replace("1.20retrans","1.20%")],"Node")
        service=self.row("node-x",[metric],"Service")
        self.alert(ledger,[row,other,malformed,service])
        a,b,c,d=observed_signal_index(ledger)["rows"]
        self.assertEqual((a["target"],a["ref"],a["timezone"]),("node/node-x",1,"unspecified"))
        self.assertEqual(a["baseline_comparison"],"validated_aggregate_baseline_current")
        self.assertEqual(a["tcp_retransmission_not_loss_rate"],dict(normal="0.10",current="1.20",unit="retrans"))
        self.assertNotEqual(a["window"],b["window"])
        self.assertEqual(b["tcp_retransmission_not_loss_rate"]["current"],"9.00")
        for unverified in (c,d):
            self.assertEqual(unverified["baseline_comparison"],"unknown")
            self.assertNotIn("tcp_retransmission_not_loss_rate",unverified)
        ambiguous=self.ledger()
        self.alert(ambiguous,[row,dict(row,evidence=other["evidence"])])
        self.assertTrue(all(r["baseline_comparison"]=="unknown"
                            and "tcp_retransmission_not_loss_rate" not in r
                            for r in observed_signal_index(ambiguous)["rows"]))

    def test_numeric_node_annotations_bounded_without_losing_observed_rows(self):
        from native_semantic_acquisition import observed_signal_index,MAX_SIGNAL_ROWS
        ledger=self.ledger()
        metric="NETWORK_QUALITY_DEGRADED [TCP Retransmission] | Normal=0.00retrans -> Current=1.00retrans"
        self.alert(ledger,[self.row("node-"+str(i),[metric],"Node") for i in range(MAX_SIGNAL_ROWS+1)])
        index=observed_signal_index(ledger)
        self.assertEqual(len(index["rows"]),MAX_SIGNAL_ROWS+1)
        self.assertEqual(sum("tcp_retransmission_not_loss_rate" in row for row in index["rows"]),MAX_SIGNAL_ROWS)
        self.assertEqual(index["additional_retransmission_comparisons_not_indexed"],1)

    def test_validated_rows_are_complete_even_above_former_limit(self):
        from native_semantic_acquisition import observed_signal_index,MAX_SIGNAL_ROWS
        ledger=self.ledger()
        self.alert(ledger,[self.row("app-"+str(i),["LATENCY_DEGRADATION [Slow Response] | observed"])
                           for i in range(MAX_SIGNAL_ROWS+2)])
        index=observed_signal_index(ledger)
        self.assertEqual(len(index["rows"]),MAX_SIGNAL_ROWS+2)
        self.assertEqual(index["additional_rows"],0)


if __name__=="__main__":
    unittest.main()
