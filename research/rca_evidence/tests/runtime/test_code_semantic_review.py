"""Positive source and runtime evidence are both required; comparison isn't proof."""
from copy import deepcopy
from unittest.mock import patch
import json
import unittest
from asrs_code_defect import code_conditions
from code_semantic_review import prepare_packet,validate_response,packet_qualification,QUALIFICATION
from asrs_semantic_stop import assess_semantic_stop,code_redraft_offer
from evidence_ledger import EvidenceLedger
from test_asrs_code_defect import add,listing,manifest


class CodeReviewTest(unittest.TestCase):
    def setUp(self):
        self.ledger=EvidenceLedger("boutique")
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package demo\nfunc f() { for {} }")
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"helper.go"},"package demo")
        self.effect={"total_log_count":5,"total_errors":1,"patterns":[{"count":1,"sample":"request processing deadline exceeded"}]}
        self.proposal={"root_cause":"code_busy_loop","fault_object":"app/demo"}

    def evaluated(self):
        c,i=code_conditions(self.ledger,self.proposal,observable=True)
        return c,i,prepare_packet(self.ledger,c,i)

    def positive_effect(self,app="demo"):
        add(self.ledger,"GetErrorLogs",{"namespace":"boutique","service_name":app},json.dumps(self.effect))

    def response(self,packet):
        return {"packet_id":packet["packet_id"],"verdict":"code_more_supported",
                "selected_cause":"code_busy_loop","files":[
                    {"ref":s["ref"],"status":"mechanism_indicated" if s["path"]=="main.go" else "no_specific_mechanism",
                     "cause":"code_busy_loop" if s["path"]=="main.go" else None,
                     "line_start":2 if s["path"]=="main.go" else None,
                     "line_end":2 if s["path"]=="main.go" else None,
                     "reason":"Controlled fixture."} for s in packet["sources"]],
                "effect_id":packet["effects"][0]["id"],"effect_quote":"deadline exceeded",
                "rationale":"Controlled fixture: compare a specific operation with a scoped observed effect."}

    def test_explicit_log_level_cannot_gain_evidentiary_weight_from_error_summary(self):
        from code_semantic_review import effect_context
        info='2026-02-03T00:00:00Z {"level":"INFO","message":"telemetry sample"}'
        detail='2026-02-03T00:00:01Z {"severity":"ERROR","message":"request processing deadline exceeded"}'
        self.effect.update(total_errors=2,patterns=[{"count":1,"sample":info},{"count":1,"sample":detail}])
        self.positive_effect()
        add(self.ledger,"GetRecentLogs",{"namespace":"boutique","service_name":"demo"},
            json.dumps([info, detail]))
        c,i,result=self.evaluated()
        p=result["packet"]
        self.assertIsNotNone(p)
        effects=p["effects"]
        self.assertEqual([(e["source"],e["effect_eligible"]) for e in effects if e["text"]==info],
                         [("GetErrorLogs",False)])
        self.assertEqual({e["source"] for e in effects if e["text"]==detail and e["effect_eligible"]},
                         {"GetErrorLogs","GetRecentLogs"})
        r=self.response(p)
        r.update(effect_id=next(e["id"] for e in effects if e["text"]==info),effect_quote="telemetry sample")
        self.assertIsNone(validate_response(p,r))
        r.update(effect_id=next(e["id"] for e in effects if e["text"]==detail),effect_quote="deadline exceeded")
        self.assertIsNotNone(validate_response(p,r))
        self.assertEqual(effect_context(self.ledger,"foreign")["status"],"no_positive_scoped_effect")

    def test_info_only_remains_context_and_cannot_create_positive_effect(self):
        from code_semantic_review import effect_context
        raw='{"severity":"info","level":"INFO","message":"reported status"}'
        self.effect.update(patterns=[{"count":1,"sample":raw}])
        self.positive_effect()
        effect=effect_context(self.ledger,"demo")
        self.assertEqual(effect["status"],"no_positive_scoped_effect")
        row,=effect["effects"]
        self.assertEqual((row["text"],row["effect_eligible"]),(raw,False))
        self.assertIsNone(self.evaluated()[2]["packet"])

    def test_unknown_or_conflicting_level_never_assumed_informational(self):
        from code_semantic_review import explicit_context_level
        for raw in (
            '{"severity":"error","level":"info","message":"unknown classification"}',
            '{"severity":3,"level":"info","message":"unknown classification"}',
            '{"severity":"warning","message":"warning stays eligible"}',
            '{"severity":"error","severity":"info","message":"duplicate severity"}',
            '2026-02-03T00:00:03ZERROR {"severity":"info","message":"ambiguous prefix"}',
            'unstructured log mentioning info',
            '{"message":"log mentions info but provides no level"}',
            '{"severity":"info","reading":NaN}',
            '{"severity":"info","reading":Infinity}',
            '{"severity":"info","reading":-Infinity}',
        ):
            with self.subTest(raw=raw):
                self.assertFalse(explicit_context_level(raw))

    def test_summary_parser_recursion_failure_retains_unknown(self):
        from code_semantic_review import explicit_context_level
        with patch("code_semantic_review.json.loads", side_effect=RecursionError):
            self.assertFalse(explicit_context_level('{"severity":"info"}'))

    def test_bound_container_oom_is_effect_input_not_mechanism_proof(self):
        from code_semantic_review import effect_context
        pod=("Name: demo-123\nNamespace: boutique\nLabels: app=demo\n"
             "Status: Running\nControlled By: ReplicaSet/demo-123\n"
             "Containers:\n  main:\n    Last State: Terminated\n      Reason: OOMKilled\n")
        args={"resource_type":"pods","namespace":"boutique","name":"demo-123"}
        add(self.ledger,"DescribeResource",args,pod)
        c,i,p=self.evaluated()
        self.assertEqual(p["status"],"ready_for_code_comparison")
        self.assertEqual([c.conditions[k] for k in "MLX"],["unknown"]*3)
        effect,=p["packet"]["effects"]
        self.assertEqual(effect["effect_kind"],"scoped_container_oom")
        self.assertEqual(effect["ref"],5)
        self.assertIn(effect["text"],pod)
        self.assertEqual(effect_context(self.ledger,"other")["status"],"no_positive_scoped_effect")
        self.assertIn("not proof of insufficient memory limits",__import__("code_semantic_review").review_prompt(p["packet"]))
        # A conflicting same-request return cannot be used to select a diagnosis.
        add(self.ledger,"DescribeResource",args,pod.replace("OOMKilled","Completed"))
        self.assertIsNone(self.evaluated()[2]["packet"])
        self.assertEqual(effect_context(self.ledger,"demo")["status"],"conflicting_effect_observations")

    def test_container_oom_text_outside_scoped_container_is_not_effect(self):
        from code_semantic_review import effect_context
        base=("Name: demo-123\nNamespace: boutique\nLabels: app=demo\n"
              "Status: Running\nControlled By: ReplicaSet/demo-123\n")
        args={"resource_type":"pods","namespace":"boutique","name":"demo-123"}
        for raw in (base+"Events:\n  Reason: OOMKilled\n",
                    base.replace("app=demo","app=foreign")+"Containers:\n  main:\n    Reason: OOMKilled\n",
                    base.replace("Namespace: boutique","Namespace: foreign")+"Containers:\n  main:\n    Reason: OOMKilled\n"):
            ledger=EvidenceLedger("boutique")
            add(ledger,"DescribeResource",args,raw)
            self.assertEqual(effect_context(ledger,"demo")["status"],"no_positive_scoped_effect")

    def test_requires_same_app_positive_effect(self):
        self.assertIsNone(self.evaluated()[2]["packet"])
        self.positive_effect("other")
        self.assertIsNone(self.evaluated()[2]["packet"])
        self.positive_effect()
        c,i,p=self.evaluated()
        self.assertIsNotNone(p["packet"])
        self.assertEqual([c.conditions[k] for k in "MLX"],["unknown"]*3)

    def test_source_only_review_requires_exhausted_paths_and_never_qualifies(self):
        c,i,p=self.evaluated()
        self.assertIsNone(prepare_packet(self.ledger,c,i,source_only=True)["packet"])
        add(self.ledger,"GetAlerts",{},"No active metric anomalies detected at this time.")
        add(self.ledger,"GetErrorLogs",{"namespace":"boutique","service_name":"demo"},"{}")
        add(self.ledger,"GetRecentLogs",{"namespace":"boutique","service_name":"demo"},"[]")
        c,i,_=self.evaluated()
        packet=prepare_packet(self.ledger,c,i,source_only=True)["packet"]
        self.assertEqual(packet["schema"],"code_source_hypothesis_v1")
        r={"packet_id":packet["packet_id"],"verdict":"undetermined","selected_cause":None,
           "effect_id":None,"effect_quote":None,"rationale":"A source hypothesis only.",
           "files":[{"ref":s["ref"],"status":"mechanism_indicated" if s["path"]=="main.go" else "no_specific_mechanism",
                     "cause":"code_busy_loop" if s["path"]=="main.go" else None,
                     "line_start":2 if s["path"]=="main.go" else None,
                     "line_end":2 if s["path"]=="main.go" else None,"reason":"Controlled fixture."}
                    for s in packet["sources"]]}
        checked=validate_response(packet,r)
        self.assertEqual(checked["status"],"structurally_valid_source_hypothesis")
        self.assertFalse(packet_qualification(packet,checked,c)["qualified"])
        self.assertIsNone(validate_response(packet,r|{"verdict":"code_more_supported","selected_cause":"code_busy_loop"}))
        self.assertIsNone(validate_response(packet,r|{"effect_id":1}))
        self.assertIsNone(validate_response(packet,r|{"packet_id":"stale"}))
        self.assertEqual([c.conditions[k] for k in "MLX"],["unknown"]*3)
        self.positive_effect()
        c,i,_=self.evaluated()
        self.assertIsNone(prepare_packet(self.ledger,c,i,source_only=True)["packet"])
        self.assertIsNotNone(prepare_packet(self.ledger,c,i)["packet"])

    def test_cause_blind_packet_and_matching_positive_review(self):
        self.positive_effect()
        c,i,p=self.evaluated()
        packet=p["packet"]
        old=packet["packet_id"]
        self.proposal["root_cause"]="code_artificial_delay"
        other,_,p2=self.evaluated()
        self.assertEqual(old,p2["packet"]["packet_id"])
        checked=validate_response(packet,self.response(packet))
        self.assertTrue(packet_qualification(packet,checked,c)["qualified"])
        self.assertFalse(packet_qualification(packet,checked,other)["qualified"])
        self.assertIs(checked["native_acceptance_authorized"],False)

    def test_fabricated_quote_unknown_file_or_wrong_effect_rejected(self):
        self.positive_effect()
        packet=self.evaluated()[2]["packet"]
        for change in ("source_id","source_ref","invented_quote","effect_quote","source_omitted","unknown_source","wrong_cause","stale_packet"):
            r=self.response(packet)
            if change=="source_id":
                next(x for x in r["files"] if x["status"]=="mechanism_indicated")["line_end"]=9999
            elif change=="source_ref":
                next(x for x in r["files"] if x["status"]=="mechanism_indicated")["ref"]=9999
            elif change=="invented_quote":
                next(x for x in r["files"] if x["status"]=="mechanism_indicated")["quote"]="fabricated"
            elif change=="effect_quote":
                r["effect_quote"]="fabricated"
            elif change=="source_omitted":
                r["files"].pop()
            elif change=="unknown_source":
                next(x for x in r["files"] if x["status"]=="no_specific_mechanism")["status"]="unknown"
            elif change=="wrong_cause":
                r["selected_cause"]="code_memory_leak"
            elif change=="stale_packet":
                r["packet_id"]="stale"
            self.assertIsNone(validate_response(packet,r),change)

    def test_presentation_normalization_does_not_relax_evidence(self):
        from semantic_response_normalization import normalize_code_response
        self.positive_effect()
        c,_,p=self.evaluated()
        packet=p["packet"]
        response=self.response(packet)
        response["rationale"]="Explanation. "*100
        response["files"][0]["reason"]="Reason. "*100
        original=deepcopy(response)
        self.assertIsNone(validate_response(packet,response))
        checked=normalize_code_response(packet,response)
        self.assertEqual(checked["normalization_edits"],["file_reason_presentation_length","rationale_presentation_length"])
        self.assertEqual(response,original)
        self.assertTrue(packet_qualification(packet,checked,c)["qualified"])
        self.assertFalse(checked["native_acceptance_authorized"])
        for change in ("missing_rationale","invalid_type","wrong_effect","missing_file","stale_packet"):
            bad=deepcopy(response)
            if change=="missing_rationale":
                bad["rationale"]=""
            elif change=="invalid_type":
                bad["rationale"]=["text"]
            elif change=="wrong_effect":
                bad["effect_quote"]="invented"
            elif change=="missing_file":
                bad["files"].pop()
            else:
                bad["packet_id"]="stale"
            self.assertIsNone(normalize_code_response(packet,bad),change)

    def test_numbered_source_citations_resolve_actual_receipt_without_model_quote(self):
        from hashlib import sha256
        from code_semantic_review import review_prompt
        self.positive_effect()
        c,i,p=self.evaluated()
        packet=p["packet"]
        self.assertEqual(packet["schema"],"code_comparison_v2")
        source=next(s for s in packet["sources"] if s["path"]=="main.go")
        self.assertEqual(source["lines"],[[1,"package demo"],[2,"func f() { for {} }"]])
        self.assertEqual(source["source_sha256"],sha256(self.ledger.raw(source["ref"]).encode()).hexdigest())
        self.assertEqual(json.loads(review_prompt(packet).rsplit("\n",1)[1]),packet)
        result=validate_response(packet,self.response(packet))
        self.assertEqual(result["code_indications"][0]["source_span_sha256"],
                         sha256(b"func f() { for {} }").hexdigest())
        tampered=deepcopy(packet)
        tampered["sources"][0]["lines"][0][1]="changed"
        self.assertIsNone(validate_response(tampered,self.response(tampered)))
        self.assertEqual([c.conditions[k] for k in "MLX"],["unknown"]*3)

    def test_native_competition_and_fresh_draft_still_required(self):
        self.positive_effect()
        c,i,p=self.evaluated()
        r=validate_response(p["packet"],self.response(p["packet"]))
        gate={"decision":"abstain","terminal_status":"stalled","acceptance_policy":"observable_sufficient",
              "observable_competition":{"positive_or_unassessed_read_rivals":[],"pending_discriminative_reads":[]}}
        def qualify(g=gate,plan=None,remaining=2,fresh=True):
            return assess_semantic_stop(self.ledger,c,i,g,plan or {"selected":None},r,
                draft_fresh=fresh,remaining_models=remaining)
        q=qualify()
        self.assertEqual(q["qualification"],QUALIFICATION)
        self.assertEqual(q["required_next_action"],"numbered_review")
        self.assertIs(q["native_acceptance_authorized"],False)
        self.assertEqual(qualify(fresh=False)["required_next_action"],"redraft_then_numbered_review")
        for changes in ({"material_rivals":["other"]},{"conflicting_candidates":["other"]},{"blocked_by":"budget"}):
            self.assertEqual(qualify(gate|changes)["decision"],"retain_native_abstention")
        self.assertEqual(qualify(plan={"selected":"pending"})["decision"],"retain_native_abstention")
        self.assertEqual(qualify(remaining=0), q)

    def test_semantic_disagreement_offers_bounded_redraft_only(self):
        self.positive_effect()
        self.proposal["root_cause"]="code_artificial_delay"
        c,i,p=self.evaluated()
        review=validate_response(p["packet"],self.response(p["packet"]))
        gate={"decision":"abstain","terminal_status":"stalled","acceptance_policy":"observable_sufficient",
              "observable_competition":{"positive_or_unassessed_read_rivals":[],"pending_discriminative_reads":[]}}
        def offer(g=gate,r=review,remaining=2,used=(),plan=None):
            return code_redraft_offer(self.ledger,c,i,g,plan or {"selected":None},r,
                remaining_models=remaining,used_packets=set(used))
        suggested=offer()
        self.assertEqual(suggested["candidate"],"code_busy_loop@app/demo")
        self.assertIs(suggested["native_acceptance_authorized"],False)
        self.assertEqual([c.conditions[k] for k in "MLX"],["unknown"]*3)
        self.assertIsNone(offer(used=[p["packet"]["packet_id"]]))
        self.assertEqual(offer(remaining=0), suggested)
        self.assertIsNone(offer(g=gate|{"conflicting_candidates":["other"]}))
        self.assertIsNone(offer(g=gate|{"material_rivals":["other"]}))
        self.assertIsNone(offer(plan={"selected":"pending"}))
        self.assertIsNone(offer(r=review|{"packet_id":"stale"}))
        self.assertIsNone(offer(r=review|{"comparative_verdict":"undetermined"}))

    def alert_sample(self):
        return {"status":"has_anomalies","alert_count":2,"alerts":[
            {"type":"Service","name":"demo","status":"ABNORMAL",
             "time_range":"2025-12-25 23:59:00 ~ 2025-12-26 00:01:00",
             "evidence":["LATENCY_DEGRADATION [Slow Response] | observed elevated latency"]},
            {"type":"Node","name":"worker","status":"ABNORMAL",
             "time_range":"invalid window","evidence":["RESOURCE_SATURATION [cpu] | high"]}]}

    def test_valid_same_app_alert_survives_invalid_identifiable_foreign_row(self):
        from asrs_performance import alert_rows
        from code_semantic_review import effect_context
        sample=self.alert_sample()
        raw=json.dumps(sample)
        self.assertIsNone(alert_rows(raw))
        add(self.ledger,"GetAlerts",{},raw)
        c,i,p=self.evaluated()
        self.assertEqual(p["status"],"ready_for_code_comparison")
        effects=p["packet"]["effects"]
        self.assertEqual(len(effects),1)
        self.assertEqual(effects[0]["text"],sample["alerts"][0]["evidence"][0])
        self.assertEqual(effects[0]["unvalidated_unrelated_alert_rows"],1)
        self.assertEqual(effect_context(self.ledger,"other")["status"],"no_positive_scoped_effect")
        self.assertEqual([c.conditions[k] for k in "MLX"],["unknown"]*3)

    def test_native_mixed_request_summary_and_metrics_are_distinct(self):
        from asrs_performance import alert_rows
        from code_semantic_review import scoped_service_alerts
        sample=self.alert_sample()
        sample["alerts"][1]={"request_method":"GET","business_action":"view product",
            "entry_service":"frontend","url":"/product/{id}","occurrences":12,
            "raw_error":"HTTPError 500"}
        raw=json.dumps(sample)
        self.assertIsNone(alert_rows(raw))
        scoped=scoped_service_alerts(raw,"demo")
        self.assertEqual(scoped["unattributed_request_error_rows"],1)
        add(self.ledger,"GetAlerts",{},raw)
        _,_,p=self.evaluated()
        self.assertEqual(p["status"],"ready_for_code_comparison")
        self.assertEqual(len(p["packet"]["effects"]),1)
        self.assertEqual(p["packet"]["effects"][0]["unattributed_request_error_rows"],1)
        sample["alerts"][1]["occurrences"]=0
        self.assertIsNone(scoped_service_alerts(json.dumps(sample),"demo"))

    def test_numeric_filesystem_effect_is_mechanism_specific_not_data_loss(self):
        sample=self.alert_sample()
        sample["alerts"]=sample["alerts"][:1]
        sample["alert_count"]=1
        metric="FILESYSTEM_WRITE_SURGE [fs_write_bytes] | Normal=0.00B/s -> Current=130908.56B/s (New Spike) | Peak=365007.86B/s"
        sample["alerts"][0]["evidence"]=[metric,"AVAILABILITY_MISSING [Data Loss] | success_rate vanished"]
        add(self.ledger,"GetAlerts",{},json.dumps(sample))
        c,i,p=self.evaluated()
        packet=p["packet"]
        self.assertIsNotNone(packet)
        effect=next(e for e in packet["effects"] if e["effect_eligible"])
        self.assertEqual(effect["compatible_code_causes"],["code_excessive_file_writes"])
        self.assertEqual(sum(e["effect_eligible"] for e in packet["effects"]),1)
        response=self.response(packet)
        response["effect_id"]=effect["id"]
        response["effect_quote"]=metric
        # Valid coordinates + a positive write metric cannot support a
        # different code mechanism. No change to source semantics is made.
        self.assertIsNone(validate_response(packet,response))
        response["selected_cause"]="code_excessive_file_writes"
        next(r for r in response["files"] if r["status"]=="mechanism_indicated")["cause"]="code_excessive_file_writes"
        checked=validate_response(packet,response)
        self.assertIsNotNone(checked)
        self.assertFalse(packet_qualification(packet,checked,c)["qualified"])
        self.assertEqual([c.conditions[k] for k in "MLX"],["unknown"]*3)
        from code_semantic_review import filesystem_write_effect
        self.assertFalse(filesystem_write_effect(metric.replace("130908.56","0.00")))
        self.assertFalse(filesystem_write_effect(metric.replace("365007.86","1.00")))
        self.assertFalse(filesystem_write_effect(metric.replace("B/s","B")))

    def test_same_target_or_ambiguous_invalid_row_and_bad_count_fail_closed(self):
        from code_semantic_review import scoped_service_alerts
        for change in ("same_target","ambiguous","bad_count","unknown_kind"):
            sample=self.alert_sample()
            if change=="same_target":
                sample["alerts"][1].update(type="Service",name="demo")
            elif change=="ambiguous":
                sample["alerts"][1].pop("name")
            elif change=="bad_count":
                sample["alert_count"]=3
            else:
                sample["alerts"][1]["type"]="Unknown"
            self.assertIsNone(scoped_service_alerts(json.dumps(sample),"demo"),change)

    def test_conflicting_runtime_return_blocks_packet(self):
        self.positive_effect()
        add(self.ledger,"GetErrorLogs",{"namespace":"boutique","service_name":"demo"},
            json.dumps(dict(self.effect,total_log_count=6)))
        self.assertEqual(self.evaluated()[2]["status"],"conflicting_effect_observations")


if __name__=="__main__":
    unittest.main()
