"""Provider-free tests for the optional ASRS policy and the actual submit hook."""
from copy import deepcopy
from dataclasses import replace
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import asrs_incident_bounded_review as incident
import asrs_ranked_stop as ranked
import test_evidence_progress as fixtures
import test_cdea_diagnostic_goals as goals
from asrs_decision import Finding
from asrs_node_scope import assess_nodes
from asrs_snapshot import evaluate_snapshot
from snapshot_read_plan import snapshot_read_plan
from test_asrs_code_defect import add


class RankedStop(unittest.TestCase):
    def setUp(self):
        self.test = fixtures.MultiMechanism()
        self.test.setUp()
        self.fx = self.test.fx
        self.source = self.test.review(self.test.rows[1:])
        self.packet = self.prepare()["packet"]
        self.response = dict(packet_id=self.packet["packet_id"], verdict="best_supported",
            material_alternative_present=False, rationale="The loop can block completion.",
            lead_span=dict(ref=3, line_start=2, line_end=2, quote="for {}"), witness_ids=[1],
            alternative_checks=[dict(span_id=1, witness_id=1, reason="Bounded wait vs no exit.")])

    def prepare(self, **kwargs):
        f = self.fx
        return incident.acceptance_input(f.ledger, kwargs.get("candidate", f.c), f.i,
            kwargs.get("gate", f.gate), f.plan, kwargs.get("source", self.source), f.reach,
            symptom="Timeout", best_effort=kwargs.get("enabled", True))

    def test_opt_in_and_prior_disagreement_only(self):
        self.assertIsNone(self.prepare(enabled=False)["packet"])
        self.assertEqual(self.packet["schema"], ranked.SCHEMA)
        self.assertIn("lead_span", incident.review_prompt(self.packet))
        mixed = self.prepare(source=self.test.review(self.test.rows))["packet"]
        self.assertEqual(mixed["schema"], "bounded_incident_review_v3")
        self.assertIsNone(incident.validate_response(mixed, self.response))
        self.assertIsNone(self.prepare(source=self.fx.review(None))["packet"])

    def test_rank_never_establishes_causal_conditions(self):
        result = incident.validate_response(self.packet, self.response)
        self.assertFalse(result["native_acceptance_authorized"])
        self.assertFalse(incident.acceptance_qualified(self.packet, result))
        self.assertFalse(ranked.qualified(self.packet, result))
        result["status"] = "structurally_valid_incident_assessment"
        self.assertTrue(ranked.qualified(self.packet, result))
        self.assertFalse(ranked.qualified(self.packet, dict(result, source_span_sha256="changed")))
        self.assertEqual([self.fx.c.conditions[k] for k in "MLX"], ["unknown"]*3)

    def test_uncertainty_is_distinct_from_refutation(self):
        for verdict in ("undetermined","refuted"):
            response = dict(self.response, verdict=verdict, witness_ids=[], alternative_checks=[], lead_span=None)
            result = incident.validate_response(self.packet, response)
            self.assertEqual(result["verdict"], verdict)
            self.assertIsNone(result["qualification"])

    def test_forged_span_stale_packet_and_incomplete_comparisons(self):
        span = self.response["lead_span"]
        for edit in (dict(ref=True),dict(line_start=3),dict(line_end=12),dict(quote="fiction"),
                     dict(ref=4),dict(quote=" "),dict(line_start=False)):
            self.assertIsNone(incident.validate_response(self.packet, dict(self.response, lead_span=span|edit)))
        for edit in (dict(packet_id="old"),dict(witness_ids=[True]),dict(witness_ids=[2]),
                     dict(alternative_checks=[]),dict(material_alternative_present=True),
                     dict(witness_ids=[1,1]),dict(extra=True)):
            self.assertIsNone(incident.validate_response(self.packet, self.response|edit))
        forged = deepcopy(self.packet)
        forged["source_context"]["sources"][0]["lines"][0][1] = "changed"
        self.assertIsNone(incident.validate_response(forged, self.response))

    def test_conflicts_refutations_budget_and_live_reads_block(self):
        for edit in (dict(material_rivals=["other"]),dict(conflicting_candidates=["other"]),
                     dict(blocked_by="budget"),dict(next_action="read")):
            self.assertIsNone(self.prepare(gate=self.fx.gate|edit)["packet"])
        for finding in (Finding(negative=frozenset({2})), Finding(source_conflicts=frozenset({1,2}))):
            self.assertIsNone(self.prepare(candidate=replace(self.fx.c, mechanism=finding))["packet"])

    def submit(self, *, enabled=True, final="supported", verdict="best_supported", budget=5, cdea=False):
        from asrs import snapshot_hooks
        f = self.fx
        lead = dict(id=1, root_cause="code_busy_loop", fault_object="app/demo")
        packet = NS(lead=1, candidates={1:lead})
        step = NS(step_id=12, action_type="submit", action_input=lead, error=None)
        state = NS(metadata={"query":"Timeout"}, stop_reason=None)
        engine = NS(component=NS(load_rules=lambda:{}, ComponentASRS=object))
        def hold(state, step, event, status, reason):
            event.update(decision=status, reason=reason)
        def review(state, packet, event):
            event["review_attempts"].append(final)
            if final == "mutated":
                f.ledger.steps[-1].observation = "changed during review"
                return dict(verdict="supported",candidate_id=1,evidence=[3]),None
            return (dict(verdict=final,candidate_id=1,evidence=[3]) if final else None, None)
        agent = NS(remaining=budget)
        def assess(state, packet, **kwargs):
            if agent.remaining == 0:
                return dict(status="semantic_review_budget_exhausted", model_calls=0)
            agent.remaining -= 1
            response = dict(self.response, packet_id=packet["packet_id"], verdict=verdict)
            if verdict != "best_supported":
                response.update(witness_ids=[], alternative_checks=[], lead_span=None)
            if verdict == "invalid":
                return dict(status="semantic_review_invalid_response")
            return dict(incident.validate_response(packet, response),status="structurally_valid_incident_assessment")
        # Replace archived harness classes and the two language model responses.
        # Keep the real ASRS evaluation, packet builder, transition and acceptance.
        modules = {"harness.hooks":NS(HarnessHooks=object), "numbered_integration":NS(NumberedReviewHooks=object),
            "claim_integration":NS(ClaimHooks=NS(hold=hold)), "shared_gap_loop":NS(append_observation=None),
            "numbered_review":NS(ReviewPacket=NS(from_draft=lambda *args:packet)),
            "diagnostic_progress":NS(bind_recovery_hook=lambda cls:cls)}
        with patch.dict(sys.modules, modules), patch("semantic_shadow.assess_shadow", return_value=self.source), \
                patch("semantic_shadow.assess_incident", side_effect=assess) as compare:
            cls = snapshot_hooks(engine,observable=True,semantic_assisted=True,native_isolation=True,
                                 automatic_acquisition=cdea,best_effort=enabled)
            hook = cls(f.ledger, NS(remaining=10), agent, {}, "", review_model=None,
                       settings=NS(goal="snapshot", review_tokens=16384, acquisition="cdea" if cdea else "native"))
            hook.request_review = review
            outcome = hook.after_action(state, step)
            event, = hook.events
            self.assertEqual(outcome is step, event["decision"]=="accept")
            return event, compare.call_count

    def test_joint_arm_routes_through_the_same_review(self):
        event, calls = self.submit(cdea=True)
        self.assertEqual((event["decision"], calls), ("accept",1))
        self.assertFalse(event["strict_followups"])
        self.assertEqual(event["ranked_submission"]["candidate"], self.fx.c.identity)

    def test_submit_keeps_original_draft_and_requires_final_review(self):
        old, calls = self.submit(enabled=False)
        self.assertEqual((old["decision"], calls), ("abstain",0))
        new, calls = self.submit()
        self.assertEqual((new["decision"], calls), ("accept",1))
        self.assertFalse(new["ranked_submission"]["confirmed"])
        self.assertEqual(new["verification"], ranked.QUALIFICATION)
        self.assertEqual(new["review_attempts"], ["supported"])
        for final in ("rejected",None):
            event, _ = self.submit(final=final)
            self.assertNotIn("ranked_submission",event)
            self.assertNotEqual(event["decision"],"accept")

    def test_changed_observation_during_final_review_is_blocked(self):
        event, calls = self.submit(final="mutated")
        self.assertEqual((event["decision"], calls), ("abstain",1))
        self.assertEqual(event["asrs_decision"]["reason"], "review_evidence_changed")
        self.assertNotIn("ranked_submission",event)

    def test_invalid_response_cannot_reach_final_review(self):
        event, calls = self.submit(verdict="invalid")
        self.assertEqual((event["decision"], calls), ("format_incomplete", 1))
        self.assertFalse(event["review_attempts"])

    def test_submit_nonpositive_or_executor_interrupted(self):
        for verdict in ("refuted","undetermined"):
            event, calls = self.submit(verdict=verdict)
            self.assertEqual((event["decision"], event["ranking_verdict"], calls), ("abstain",verdict,1))
            self.assertFalse(event["review_attempts"])
        from asrs_draft_score import terminal_draft
        from asrs_runtime_audit import summarize_events
        for remaining, action in ((0, "incident_review"), (1, "review")):
            event, calls = self.submit(budget=remaining)
            self.assertEqual((event["decision"],calls), ("max_steps",1))
            self.assertFalse(event["review_attempts"])
            self.assertNotIn("ranked_submission", event)
            self.assertEqual(event["execution_limit"]["planned_action"], action)
            self.assertFalse(event["execution_limit"]["native_acceptance_authorized"])
            self.assertEqual(event["asrs_decision"]["terminal_status"], "execution_limit")
            self.assertEqual(terminal_draft(dict(status="max_steps"),[event]), (None,"execution_limit"))
            audit = summarize_events([event])["last_review"]
            self.assertEqual(audit["execution_limit"]["planned_action"], action)
            self.assertEqual(audit["gate"]["terminal"], "execution_limit")
            if remaining:
                self.assertEqual(event["planned_asrs_decision"]["decision"], "accept")
                self.assertEqual(event["stop_transitions"][-1]["action"], "review")


    def test_ranked_acceptance_replays_charged_receipts_and_comparison(self):
        import json
        from hashlib import sha256
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from code_semantic_review import review_prompt as source_prompt
        from semantic_response_normalization import normalize_code_response
        from semantic_experiment_guard import verify_semantic_result
        event, _ = self.submit()
        f = self.fx
        source_response = dict(packet_id=f.packet["packet_id"], files=self.test.rows[1:],
            verdict="undetermined", selected_cause=None, effect_id=None, effect_quote=None,
            rationale="Source only.")
        source = normalize_code_response(f.packet, source_response)
        event["performance_semantic_shadow"] = dict(source, request_round=2)
        reach = event.get("post_discrimination_reachability") or event.get("native_gap_reachability")
        packet = incident.acceptance_input(f.ledger,f.c,f.i,event["native_gate_before_semantic"],
            event["runtime_plan"],source,reach,symptom="Timeout",strict_followups=[],best_effort=True)["packet"]
        self.assertIsNotNone(packet)
        response = dict(self.response,packet_id=packet["packet_id"])
        event["bounded_incident_review"] = dict(incident.validate_response(packet,response),
            request_round=3,status="structurally_valid_incident_assessment")
        event["review_attempts"] = [{"model_call":4}]
        def journal_row(packet, raw, prompt, index):
            return dict(round=index,packet_id=packet["packet_id"],request_kind="performance_semantic_shadow",
                status="received",finish_reason="stop",text=json.dumps(raw),
                prompt_sha256=sha256(prompt(packet).encode()).hexdigest())
        journal=[journal_row(f.packet,source_response,source_prompt,2),
                 journal_row(packet,response,incident.review_prompt,3)]
        result=dict(status="accept",asrs_policy_version="ranked_observable_v1")
        execution=dict(semantic_mode="assisted",asrs_policy_version="ranked_observable_v1")
        with TemporaryDirectory() as folder:
            path=Path(folder)
            def write(name,value):
                (path/name).write_text(json.dumps(value),encoding="utf-8")
            write("execution.json",execution)
            write("trace.json",dict(metadata=dict(namespace=f.ledger.namespace,query="Timeout")))
            write("observations.json",[dict(step=e["step"],tool=e["tool"],arguments=e["args"],
                observation=step.observation,observation_sha256=e["observation_sha256"],error=e.get("error"))
                for e,step in zip(f.ledger.entries,f.ledger.steps,strict=True)])
            def write_journal(rows):
                (path/"model.jsonl").write_text("\n".join(map(json.dumps,rows)),encoding="utf-8")
            write_journal(journal)
            verify_semantic_result(path,"assisted",result,[event])
            for tampered in (dict(event,ranked_submission=dict(event["ranked_submission"],confirmed=True)),
                             dict(event,review_attempts=[{"model_call":2}])):
                with self.assertRaises(ValueError):
                    verify_semantic_result(path,"assisted",result,[tampered])
            write_journal([journal[0],dict(journal[1],text=json.dumps(dict(response,verdict="refuted")))])
            with self.assertRaises(ValueError):
                verify_semantic_result(path,"assisted",result,[event])
            write_journal(journal)
            write("execution.json",dict(semantic_mode="assisted"))
            with self.assertRaises(ValueError):
                verify_semantic_result(path,"assisted",result,[event])


class NodeScope(unittest.TestCase):
    setUp = goals.PlacementQuestionTests.setUp

    def row(self, target="node/host-x"):
        row = evaluate_snapshot(self.ledger, dict(root_cause="node_network_delay", fault_object=target),
                                None, {}, observable=True)
        return assess_nodes(self.ledger,[row],row[0].identity)[0]

    def test_plan_requires_full_missing_batch(self):
        c, i = self.row()
        self.assertEqual(len(i["next_checks"]), 2)
        for budget in (1,2):
            plan, action = snapshot_read_plan([(c,i)], c.identity, self.ledger,self.registry, set(), budget,
                "cdea", investigate_competitors=True, include_material_rivals=True, multi_candidate=True,
                material_only=True)
            self.assertIsNotNone(action)
            self.assertEqual(plan["candidate_read_sets"][0]["nominal_reads_to_current_batch"], 2)
        add(self.ledger,"GetResources",self.labels,self.label_raw)
        self.assertEqual(len(self.row()[1]["next_checks"]),1)

    def test_only_independent_same_object_binding(self):
        add(self.ledger,"GetResources",self.labels,self.label_raw)
        add(self.ledger,"GetResources",self.wide,self.wide_raw.replace("host-y","host-x"))
        c, i = self.row()
        self.assertEqual(c.conditions, dict(B="supported",M="unknown",L="unknown",X="unknown"))
        self.assertEqual(i["conditions"]["B"]["positive"], [1,2,3])
        self.assertFalse(i["node_scope_assessment"]["mechanism_verified"])
        add(self.ledger,"GetResources",self.wide,self.wide_raw)
        self.assertEqual(self.row()[0].conditions["B"],"unknown")

    def test_disjoint_nodes_do_not_verify_each_other(self):
        add(self.ledger,"GetResources",self.labels,self.label_raw)
        add(self.ledger,"GetResources",self.wide,self.wide_raw)
        for target in ("node/host-x","node/host-y"):
            c,i = self.row(target)
            self.assertEqual(set(c.conditions.values()), {"unknown"})
            offer, = i["next_checks"]
            self.assertEqual(offer["tool"], "DescribeResource")
            self.assertEqual(offer["arguments"]["name"], target.split("/")[1])
            self.assertEqual(offer["basis"], 1 if target.endswith("host-x") else 3)


    def test_network_comparison_preserves_indirect_scope(self):
        add(self.ledger,"GetResources",self.labels,self.label_raw)
        add(self.ledger,"GetResources",self.wide,self.wide_raw)
        c,i = self.row("node/host-y")
        report = i["node_scope_assessment"]["mechanism_context"]
        self.assertEqual(report["status"], "indirect_observations_mechanism_undetermined")
        window, = report["windows"]
        self.assertEqual(window["node_signals"], [])
        self.assertEqual(window["other_candidate_nodes"], ["node/host-x"])
        self.assertEqual(window["services"][0]["scope"], "single_displayed_node")
        self.assertFalse(report["direct_delay_measurement"])
        self.assertFalse(report["direct_loss_measurement"])
        self.assertFalse(report["mechanism_distinguished"])
        self.assertEqual(set(c.conditions.values()), {"unknown"})

    def test_shared_placement_does_not_become_mechanism_proof(self):
        from asrs_node_scope import network_mechanism_context
        from asrs_performance import performance_context
        context = performance_context(self.ledger, observable=True)
        placement = dict(app_nodes={"app/demo":["node/host-x","node/host-y"]},
                         basis_refs=[2,3], conflicting_pod_count=0)
        report = network_mechanism_context(context, placement, "node/host-x")
        self.assertEqual(report["windows"][0]["services"][0]["scope"], "shared_displayed_nodes")
        self.assertFalse(report["mechanism_distinguished"])
        self.assertEqual(network_mechanism_context(context,
            dict(placement, conflicting_pod_count=1),"node/host-x")["windows"], [])
        report = network_mechanism_context(dict(context, source_conflicts=[1,2]),
                                           placement,"node/host-x")
        self.assertEqual(report["status"], "unverified_alert_scope")
        self.assertEqual(report["windows"], [])


    @staticmethod
    def node_description(name, roles="worker"):
        return (f"Name: {name}\nRoles: {roles}\nConditions:\n"
                "Addresses:\nCapacity:\nAllocatable:\n")

    def test_indirect_candidate_description_binds_identity_only(self):
        add(self.ledger,"GetResources",self.labels,self.label_raw)
        add(self.ledger,"GetResources",self.wide,self.wide_raw)
        args = {"resource_type":"nodes","name":"host-y"}
        add(self.ledger,"DescribeResource",args,self.node_description("host-y"))
        c,i = self.row("node/host-y")
        self.assertEqual(c.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))
        self.assertEqual(i["conditions"]["B"]["positive"],[4])
        self.assertEqual(i["node_scope_assessment"]["status"],"independently_described_node_identity")
        self.assertFalse(i["node_scope_assessment"]["mechanism_verified"])
        self.assertIn("M",i["native_condition_limits"])
        self.assertEqual(self.row("node/host-x")[0].conditions["B"],"unknown")

    def test_node_identity_ignores_unrelated_change_but_not_mismatch(self):
        args = {"resource_type":"nodes","name":"host-x"}
        add(self.ledger,"DescribeResource",args,self.node_description("host-x"))
        add(self.ledger,"DescribeResource",args,self.node_description("host-x","other"))
        self.assertEqual(self.row()[0].conditions["B"],"supported")
        add(self.ledger,"DescribeResource",args,self.node_description("host-y"))
        c,i = self.row()
        self.assertEqual(c.conditions,dict(B="conflict",M="unknown",L="unknown",X="unknown"))
        self.assertEqual(i["node_scope_assessment"]["status"],"conflicting_node_description")

    def test_unanchored_or_malformed_description_does_not_bind(self):
        add(self.ledger,"DescribeResource",{"resource_type":"nodes","name":"host-z"},
            self.node_description("host-z"))
        self.assertEqual(self.row("node/host-z")[0].conditions["B"],"unknown")
        add(self.ledger,"GetResources",self.labels,self.label_raw)
        add(self.ledger,"GetResources",self.wide,self.wide_raw)
        add(self.ledger,"DescribeResource",{"resource_type":"nodes","name":"host-y"},"Name: host-y")
        c,i = self.row("node/host-y")
        self.assertEqual(c.conditions["B"],"unknown")
        self.assertFalse(i["next_checks"])



class RankedPlan(unittest.TestCase):
    def test_frozen_policy_and_arm_isolation(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import native_main_experiment as exp
        with patch.multiple(exp,revision=lambda root:"revision",
                native_source_fingerprint=lambda root:"native",
                research_source_fingerprint=lambda:"research",
                case_fingerprint=lambda root,case:{"case":case}):
            args=dict(cohort_digest=None,model="fixture",temperature=0,qwen=False,
                      settings=dict(tools=20,models=20,diagnostic_tokens=4096,review_tokens=16384),seed=1)
            case="boutique/performance/1"
            old=exp.make_plan(exp.ROOT,[case],**args)
            new=exp.make_plan(exp.ROOT,[case],**args,ranked_asrs=True)
            self.assertNotIn("ranked_asrs",old)
            self.assertNotEqual(old["plan_id"],new["plan_id"])
            self.assertEqual(old["assignments"],new["assignments"])
            self.assertEqual(exp.verify_plan(exp.ROOT,new),new)
            with self.assertRaises(ValueError):
                exp.verify_plan(exp.ROOT,dict(new,ranked_asrs=False))
            with self.assertRaises(ValueError):
                exp.make_plan(exp.ROOT,[case],**args,ranked_asrs="true")
            with TemporaryDirectory() as folder:
                for arm in exp.ARMS:
                    path=Path(folder)/arm
                    path.mkdir()
                    exp.write_execution(path,arm,new,0,fixture=True)
                    marker=json.loads((path/"execution.json").read_text()).get("asrs_policy_version")
                    self.assertEqual(marker,"ranked_observable_v1" if exp.FLAGS[arm][1] else None)


    def test_ranked_outcomes_do_not_conflate_abstention_with_incorrect_acceptance(self):
        import native_main_experiment as exp
        a=exp.ARMS[2]
        b=exp.ARMS[3]
        rows=[dict(case=c,arm=arm,status=status,ranked_submission=ranked)
              for c,arm,status,ranked in [
                  ("1",a,"accept",True),("2",a,"accept",True),
                  ("3",a,"abstain",False),("4",a,"accept",False),
                  ("1",b,"accept",True),("2",b,"accept",False),
                  ("1",exp.ARMS[1],"accept",False)]]
        metrics={("1",a):{"JRA":1},("2",a):{"JRA":0},
                 ("3",a):{"JRA":0},("4",a):{"JRA":1},("2",b):{"JRA":0}}
        self.assertEqual(exp.ranked_outcomes(rows,metrics),{
            a:{"ranked_correct":1,"ranked_incorrect":1,"other_acceptance_correct":1},
            b:{"ranked_unscored":1,"other_acceptance_incorrect":1}})
