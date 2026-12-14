import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from cdea_prompt_context import render_cdea_context
from cdea_online_state import OnlineLedger, PAUSE, MARKER, POLICY, verify_delivery, transitions
from test_asrs_code_defect import add
import test_cdea_diagnostic_goals as goal


class OnlineStateTests(unittest.TestCase):
    def setUp(self):
        self.fx=goal.PlacementQuestionTests()
        self.fx.setUp()
        self.ledger=OnlineLedger("boutique")
        self.view={"admitted_options":[], "conditional_comparison_option":None}
        self.acq=NS(registry=self.fx.registry,tools=NS(remaining=10), records=[],
                    material_frontier=lambda:self.view,recovery_frontier=lambda:"admitted",
                    local_evidence_context=lambda **kw:"")
        self.stalled={"explain_network_scope_and_mechanism"}

    def alerts(self, value="0.70"):
        source=self.fx.ledger.steps[0]
        raw=source.observation.replace("| observed","| Normal=0.00retrans -> Current="+value+"retrans (New Spike)")
        add(self.ledger,"GetAlerts",{},raw)

    def test_placement_adds_scope_without_causal_credit(self):
        self.alerts()
        add(self.ledger,"GetResources",self.fx.labels,self.fx.label_raw)
        self.assertEqual(self.ledger.state["R"],[])
        add(self.ledger,"GetResources",self.fx.wide,self.fx.wide_raw)
        s=self.ledger.state
        self.assertEqual(s["R"][0]["refs"],[2,3])
        self.assertEqual(s["R"][0]["node"],"node/host-y")
        self.assertTrue(s["P"]["relation_change"])
        self.assertEqual(len(s["P"]["added"]),2)
        self.assertTrue(all(set(s["V"][h].values())=={"unknown"} for h in s["P"]["added"]))
        self.assertTrue(any(g[2]=="Coverage" for g in s["G"]))
        add(self.ledger,"GetResources",self.fx.wide,self.fx.wide_raw.replace("host-y","host-z"))
        self.assertEqual(self.ledger.state["R"],[])
        self.assertEqual(self.ledger.state["P"]["kind"],"conflict_present")
        self.assertEqual(len(self.ledger.state["P"]["removed"]),2)

    def test_stalled_hook_delivers_once_without_rearming_on_source_coverage(self):
        from native_progress import NativeProgress, NO_PROGRESS_INTERVAL
        progress = NativeProgress()
        self.alerts()
        self.acq.ledger = self.ledger
        self.acq._evaluated_local = lambda:self.ledger.evaluated

        def request(turn, models=8):
            progress.question_guidance(turn, self.acq)
            stalled = progress.stalled_questions()
            body = self.ledger.project(self.acq, models, stalled)
            return json.JSONDecoder().raw_decode(body[len(MARKER):])[0]

        clock = NO_PROGRESS_INTERVAL
        self.assertNotIn("synthesis_handoff", request(1))
        self.view["conditional_comparison_option"] = {"tool":"read"}
        self.assertNotIn("synthesis_handoff", request(clock+1))
        self.view["conditional_comparison_option"] = None
        row, = request(clock+2, models=0)["synthesis_handoff"]["comparisons"]
        self.assertEqual(row["basis_refs"], [1])
        self.assertTrue(row["aggregate_context"]["slow_services"])
        self.assertEqual(set(row["unavailable_in_validated_planner"]),
                         {"path_scoped_network_delay","path_scoped_packet_loss_rate","executed_request_path"})
        self.assertNotIn("synthesis_handoff", request(clock+3))
        from test_asrs_code_defect import listing
        slow_app = row["aggregate_context"]["slow_services"][0].partition("/")[2]
        add(self.ledger,"ListCodeFiles",{"app_name":slow_app},listing())
        add(self.ledger,"GetSourceCode",{"file_path":"main.go","app_name":slow_app},"package demo")
        self.assertNotIn("synthesis_handoff", request(clock+4))
        # Actual placement changes which locations the aggregate observation
        # can be compared against; let the new question clock age naturally.
        add(self.ledger,"GetResources",self.fx.labels,self.fx.label_raw)
        add(self.ledger,"GetResources",self.fx.wide,self.fx.wide_raw)
        self.assertNotIn("synthesis_handoff", request(clock+5))
        row, = request(2*clock+5)["synthesis_handoff"]["comparisons"]
        self.assertEqual(row["displayed_placement"]["refs"], [4,5])
        self.assertNotIn("synthesis_handoff", request(2*clock+6))
        self.assertEqual(sum(f["synthesis_handoff"] for f in self.ledger.frames),2)
        self.assertEqual(len(self.ledger.entries),5)

    def test_scope_survives_clock_to_model_projection(self):
        from native_progress import NativeProgress, NO_PROGRESS_INTERVAL
        progress = NativeProgress()
        self.alerts()
        self.acq.ledger = self.ledger
        self.acq._evaluated_local = lambda:self.ledger.evaluated
        a = dict(goal="resource_comparison", window="alpha", target="app/demo",
                 dimension="cpu", entry="front", basis_refs=[1])
        b = dict(a, window="beta")
        rows = [a]

        def project(stalled):
            prompt = self.ledger.project(self.acq, 0, stalled)
            return json.JSONDecoder().raw_decode(prompt[len(MARKER):])[0]

        def request(turn):
            progress.question_guidance(turn, self.acq)
            return project(progress.stalled_questions())

        with patch("cdea_diagnostic_goals.diagnostic_questions", return_value=rows), \
             patch("cdea_online_state.diagnostic_questions", return_value=rows):
            n = NO_PROGRESS_INTERVAL
            self.assertEqual(request(1)["mode"], "monitor")
            rows.append(b)
            self.assertEqual(project({a["goal"]})["mode"], "monitor")
            result = request(n+1)
            row, = result["synthesis_handoff"]["comparisons"]
            self.assertEqual(row["scope"]["window"], "alpha")
            self.assertEqual(result["unchanged_scopes"], [row["scope"]])
            a["configuration_observed"] = True
            self.assertEqual(request(n+2)["mode"], "monitor")
            self.view["admitted_options"] = [{"tool":"pending"}]
            self.assertEqual(request(2*n+1)["mode"], "material_offer")
            self.view["admitted_options"] = []
            result = request(2*n+1)
            row, = result["synthesis_handoff"]["comparisons"]
            self.assertEqual(row["scope"]["window"], "beta")
            row, = request(2*n+2)["synthesis_handoff"]["comparisons"]
            self.assertEqual(row["scope"]["window"], "alpha")
            self.assertNotIn("synthesis_handoff", request(2*n+3))
            rows[:] = [dict(a, target="app/new")]
            self.assertEqual(project(progress.stalled_questions())["mode"], "monitor")

    def test_request_bound_handoff_recovers_once_and_preserves_native_submit(self):
        self.alerts()
        life=self.ledger.handoff_lifecycle

        def request(step, action_kind):
            body=self.ledger.project(self.acq,8,self.stalled,request_step=step)
            before=len(life.events)
            prompt="native tools and Submit kept" + body
            life.bind_prompt(step,prompt)
            first=len(life.events)-before
            life.observe(NS(step_id=step,prompt=prompt,action_type=action_kind))
            return json.JSONDecoder().raw_decode(body[len(MARKER):])[0], first

        opening,sent=request(8,"invalid")
        self.assertEqual(sent,3)
        self.assertIn("synthesis_handoff",opening)
        # A material offer for a different live question does not cancel the
        # validated absence of direct network measurement for this scope.
        self.view["admitted_options"]=[dict(tool="other")]
        recovery,sent=request(9,"invalid")
        self.assertEqual(sent,3)
        self.assertEqual(recovery["mode"],"material_offer")
        self.assertNotIn("synthesis_handoff",recovery)
        only,=recovery["synthesis_format_recovery"]["unresolved"]
        self.assertEqual(set(only["gaps"]),{"path_scoped_network_delay",
                                         "path_scoped_packet_loss_rate","executed_request_path"})
        self.assertNotIn("aggregate_context",only)
        self.assertNotIn("synthesis_format_recovery",request(10,"submit")[0])
        self.assertEqual(len(life.events),12)
        self.assertTrue(all(state=="invalid_after_format_recovery" for state in life.records.values()))
        self.assertEqual(len(self.ledger.entries),1)
        self.assertEqual({f["prefix"] for f in self.ledger.frames},{1})

    def test_signal_has_no_threshold_or_mechanism_credit(self):
        self.alerts("8.49")
        def prompt():
            return self.ledger.project(self.acq,4,set())+render_cdea_context(self.ledger,self.acq)
        self.assertEqual(prompt().count("8.49"),1)
        self.assertEqual(prompt().count("tcp_retransmission_not_loss_rate"),1)
        self.assertTrue(all(v["M"]=="unknown" for v in self.ledger.state["V"].values()))
        self.alerts("8.49")
        self.assertEqual(self.ledger.state["P"]["kind"],"repeat")
        self.assertEqual(prompt().count("8.49"),1)
        self.alerts("0.70")
        conflicted=prompt()
        self.assertNotIn("8.49",conflicted)
        self.assertNotIn("0.70",conflicted)
        self.assertIn('"baseline_comparison":"unknown"',conflicted)
        self.assertTrue(self.ledger.state["conflicts"])

    def test_failed_and_duplicate_not_credited(self):
        self.alerts()
        self.alerts()
        self.assertEqual(self.ledger.state["P"]["kind"],"repeat")
        add(self.ledger,"GetErrorLogs",{},"",error="unavailable")
        self.assertEqual(self.ledger.state["P"]["kind"],"unavailable")
        self.assertEqual(self.ledger.state["E"],[1,2,3])
        self.assertFalse(self.ledger.state["P"]["changes"])

    def test_pause_is_advisory_and_reversible(self):
        self.assertEqual(self.ledger.project(self.acq,8,set()),"")
        self.alerts()
        self.assertIn(PAUSE,self.ledger.project(self.acq,7,self.stalled))
        original=self.ledger.state["V"]
        self.view["conditional_comparison_option"]={"tool":"read"}
        self.assertIn("conditional_offer",self.ledger.project(self.acq,6,self.stalled))
        self.view["admitted_options"]=[{}]
        self.assertIn("material_offer",self.ledger.project(self.acq,5,self.stalled))
        self.acq.tools.remaining=0
        self.assertIn("material_offer",self.ledger.project(self.acq,0,self.stalled))
        self.assertEqual(original,self.ledger.state["V"])
        self.assertEqual(len(self.ledger.entries),1)

    def test_displayed_sources_and_static_edges_are_only_inputs(self):
        from test_asrs_code_defect import listing
        from test_incident_path_witness import tree
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        args={"file_path":"main.go","app_name":"demo"}
        add(self.ledger,"GetSourceCode",args,"package demo")
        self.assertEqual(self.ledger.state["sources"]["demo"]["observed_count"],1)
        self.assertEqual(self.ledger.state["P"]["kind"],"displayed_source_coverage_changed")
        add(self.ledger,"GetServiceDependencies",{"service_name":"entry"},tree("entry","└── demo"))
        self.assertEqual(self.ledger.state["R"][0]["kind"],"static_dependency")
        self.assertFalse(self.ledger.state["P"]["changes"])
        add(self.ledger,"GetServiceDependencies",{"service_name":"entry"},tree("entry","└── other"))
        self.assertFalse(self.ledger.state["R"])
        self.assertEqual(self.ledger.state["P"]["kind"],"conflict_present")

    def test_verdict_transition_preserves_withdrawal(self):
        before={"h":{"M":"supported"}}
        self.assertEqual(transitions(before,{}),[["h","M","supported",None]])
        self.assertEqual(transitions({},{"h":{"B":"unknown"}}),[])
        self.assertEqual(transitions(before,{"h":{"M":"refuted"}}),[["h","M","supported","refuted"]])

    def test_projection_and_receipt_validation(self):
        self.ledger.project(self.acq,7,set())
        self.alerts()
        message=self.ledger.project(self.acq,6,set())
        self.assertIn(MARKER,message)
        audit=json.loads(json.dumps(self.ledger.export([])))
        trace={"steps":[{"prompt":"original"},{"prompt":"original"+message}]}
        result={"online_evidence":audit}
        verify_delivery(trace,self.ledger.entries,result,True)
        with self.assertRaises(ValueError):
            verify_delivery(trace,self.ledger.entries,result,False)
        with self.assertRaises(ValueError):
            verify_delivery({"steps":[{"prompt":"original"}]},self.ledger.entries,result,True)
        audit["state"]["A"][0]["sha256"]="changed"
        with self.assertRaises(ValueError):
            verify_delivery(trace,self.ledger.entries,result,True)

    def test_frozen_policy_and_arm_isolation(self):
        import native_main_experiment as exp
        with patch.multiple(exp,revision=lambda root:"r",native_source_fingerprint=lambda root:"n",
                research_source_fingerprint=lambda:"f",case_fingerprint=lambda root,case:{"case":case}):
            args=dict(cohort_digest=None,model="fixture",temperature=0,qwen=False,seed=7,
                      settings=dict(tools=20,models=20,diagnostic_tokens=4096,review_tokens=16384))
            def make(**kw):
                return exp.make_plan(exp.ROOT,["boutique/performance/1"],**args,**kw)
            self.assertNotIn("stateful_cdea",make())
            plan=make(stateful_cdea=True,selected_arms=["native_cdea"])
            self.assertEqual(plan,exp.verify_plan(exp.ROOT,plan))
            self.assertEqual(exp.frozen_cdea_policy(plan,True),POLICY)
            self.assertIsNone(exp.frozen_cdea_policy(plan,False))
            self.assertIsNone(exp.frozen_asrs_policy(plan,False))
            for kw in (dict(focused_cdea=True),dict(selected_arms=["native_asrs"])):
                with self.assertRaises(ValueError):
                    make(stateful_cdea=True,**kw)
