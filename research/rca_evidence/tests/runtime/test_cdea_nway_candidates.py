import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from dataclasses import replace

from cdea import advice_decision
from cdea_actions import CandidateReadCapability, Check
from cdea_candidate_sets import build_sets, bounded_view, connectivity_readback, usable_refs
from candidate_action_value import nway_tests
from test_candidate_action_value import action as ordinary_action
from native_baseline import ROOT


TEST_SCOPE=("local-incident","sandbox","app/demo")


def action(name,h,k,group=None,*,kind="direct_discriminator",scope=TEST_SCOPE):
    out=ordinary_action(name,h,k,group)
    label,goal,_,_=out.candidate_groups[0]
    cap=CandidateReadCapability(label,goal,h,k,scope,kind,"scoped_local_predicate",
                               "test_registered_validator",(1,))
    return replace(out,evidence_refs=(1,),candidate_read_capabilities=(cap,))


def finding(verdict="unknown", refs=()):
    return dict(verdict=verdict,positive=list(refs) if verdict=="supported" else [],
                negative=list(refs) if verdict=="refuted" else [],source_conflicts=[])


class TypedCandidateSetTests(unittest.TestCase):
    def setUp(self):
        self.ledger=SimpleNamespace(entries=[dict(step=i,status="observed",error=None,tool="Read",
                    observation_sha256=str(i)*64) for i in range(1,7)])
        self.questions={}
        for i,h in enumerate(("hyp_a@app/demo","hyp_b@app/demo","hyp_c@app/demo"),1):
            self.questions[h]=dict(scope=["local-incident","sandbox","app/demo"],
                conditions=dict(B=finding("supported",[i]),M=finding(),L=finding(),X=finding()))
        self.a,self.b,self.c=sorted(self.questions)
        self.questions[self.a]["conditions"]["M"]=finding("supported",[4])
        self.questions[self.c]["conditions"]["L"]=finding("supported",[5])
        self.population=build_sets(self.ledger,self.questions,[])

    def test_three_candidates_with_distinct_evidence_and_open_universe(self):
        g,=self.population["sets"]
        self.assertEqual(g["kind"],"bound_local")
        self.assertEqual([x["candidate"] for x in g["members"]],[self.a,self.b,self.c])
        self.assertEqual([x["conditions"]["B"]["positive"] for x in g["members"]],[[1],[2],[3]])
        self.assertEqual(g["members"][0]["conditions"]["M"]["positive"],[4])
        self.assertEqual(g["members"][2]["conditions"]["L"]["positive"],[5])
        self.assertEqual(g["coverage"],"unknown")
        self.assertEqual(g["relation"],"may_cooccur_not_assumed_exclusive")
        self.assertEqual(g["ranking"],"none")
        view=bounded_view(self.population,max_members=2)
        self.assertEqual(view["sets"][0]["omitted_members"],1)
        self.assertEqual(view["coverage"],"unknown")

    def test_same_axis_contrast_can_be_bound_to_distinct_receipts(self):
        self.questions[self.b]["conditions"]["M"]=finding("refuted",[6])
        sets=build_sets(self.ledger,self.questions,[])
        cohort,=sets["sets"]
        a,b,c=cohort["members"]
        self.assertEqual(a["conditions"]["M"]["positive"],[4])
        self.assertEqual(b["conditions"]["M"]["negative"],[6])
        self.assertEqual(b["status"],"locally_refuted")
        self.assertEqual(c["conditions"]["M"]["verdict"],"unknown")
        self.assertEqual(cohort["coverage"],"unknown")
        self.assertEqual(cohort["relation"],"may_cooccur_not_assumed_exclusive")
        read=action("Compare",self.c,"M")
        declared,=nway_tests(read,[read],2,sets)
        self.assertEqual(declared["targets"],[self.c])
        self.assertEqual(declared["other_candidates"],[self.a])
        self.assertEqual(declared["interpretation"],"partial_local_discriminator_not_elimination")

    def test_real_planner_uses_a_verified_local_negative_without_retaking_its_read(self):
        a,b=self.a,self.b
        rows={h:self.questions[h] for h in (a,b)}
        rows[a]["conditions"].update(B=finding("supported",[2]),L=finding("refuted",[6]))
        coverage=ordinary_action("A","outside","L")
        probe=action("B",b,"L")
        old=advice_decision("ask",[coverage,probe],1)
        self.assertEqual(old["selected"],coverage.signature)
        plan=advice_decision("ask",[coverage,probe],1,
                            candidate_state={"candidate_sets":build_sets(self.ledger,rows,[])})
        self.assertEqual(plan["selected"],probe.signature)
        opportunity,=plan["candidate_value_priority"]["selected_nway_tests"]
        self.assertEqual(opportunity["targets"],[b])
        self.assertEqual(opportunity["local_refuted_comparators"],
                         [dict(candidate=a,negative_refs=[6],shared_object_refs=[2])])
        self.assertEqual(opportunity["incident_equivalence"],"not_inferred")
        self.assertEqual(opportunity["interpretation"],"partial_local_discriminator_not_elimination")
        blocked=action("C",a,"M")
        self.assertEqual(nway_tests(blocked,[blocked],1,build_sets(self.ledger,rows,[])),[])

    def test_local_negative_without_a_valid_same_axis_and_shared_scope_is_unusable(self):
        from copy import deepcopy
        a,b=self.a,self.b
        probe=action("B",b,"L")
        rows={h:deepcopy(self.questions[h]) for h in (a,b)}
        rows[a]["conditions"].update(B=finding("supported",[2]),L=finding("refuted",[6]))
        for defect in ("wrong_axis","wrong_scope","wrong_binding","unavailable","conflict"):
            with self.subTest(defect=defect):
                state=deepcopy(rows)
                ledger=deepcopy(self.ledger)
                if defect=="wrong_axis":
                    state[a]["conditions"].update(M=finding("refuted",[6]),L=finding())
                if defect=="wrong_scope":
                    state[a]["scope"]=["other"]
                if defect=="wrong_binding":
                    state[a]["conditions"]["B"]=finding("supported",[1])
                if defect=="unavailable":
                    ledger.entries[-1]["error"]="not captured"
                if defect=="conflict":
                    state[a]["conditions"]["X"]=dict(finding("conflict"),source_conflicts=[5])
                found=nway_tests(probe,[probe],1,build_sets(ledger,state,[]))
                self.assertTrue(all("local_refuted_comparators" not in x for x in found))
                self.assertTrue(all(x["priority"]==1 for x in found))

    def test_scope_mismatch_and_unavailability_do_not_create_rivals(self):
        self.ledger.entries[1]["status"]="unknown"
        self.questions[self.c]["scope"]=["another-incident","sandbox","app/demo"]
        self.assertEqual(build_sets(self.ledger,self.questions,[])["sets"],[])
        self.questions[self.c]["scope"]=self.questions[self.a]["scope"]
        self.ledger.entries[4]["status"]="error"
        row=build_sets(self.ledger,self.questions,[])["sets"][0]["members"][-1]
        self.assertEqual(row["candidate"],self.c)
        self.assertEqual(row["conditions"]["L"]["verdict"],"unknown")
        self.assertEqual(row["conditions"]["L"]["negative"],[])

    def test_false_distinctness_from_equal_batch_or_nonlocal_axis(self):
        full=build_sets(self.ledger,{h:dict(row,conditions=dict(row["conditions"],M=finding()))
                                     for h,row in self.questions.items()},[])
        one=action("Probe",self.a,"M")
        label,goal,_,_=one.candidate_groups[0]
        uniform=replace(one,candidate_groups=tuple((label,goal,h,"M") for h in (self.a,self.b,self.c)),
            candidate_read_capabilities=tuple(replace(one.candidate_read_capabilities[0],candidate=h)
                                              for h in (self.a,self.b,self.c)))
        self.assertEqual(nway_tests(uniform,[uniform],3,full),[])
        unbound=action("Discover",self.a,"B")
        self.assertEqual(nway_tests(unbound,[unbound],3,full),[])

    def test_real_planner_nway_discriminator_beats_ordinary_coverage_only_if_stronger(self):
        coverage=action("A","outside","M")
        g=frozenset({coverage.signature})
        label=frozenset({"another-coverage-obligation"})
        coverage=replace(coverage,read_groups=coverage.read_groups+((label,g),),
            condition_groups=coverage.condition_groups+((label,g,"L"),),
            candidate_groups=coverage.candidate_groups+((label,g,"outside","L"),))
        probe=action("B",self.b,"M")
        checks=[coverage,probe]
        baseline=advice_decision("ask",checks,2)
        self.assertEqual(baseline["selected"],coverage.signature)
        decision=advice_decision("ask",checks,2,candidate_state={"candidate_sets":self.population})
        self.assertEqual(decision["selected"],probe.signature)
        selected,=decision["candidate_value_priority"]["selected_nway_tests"]
        self.assertEqual(selected["targets"],[self.b])
        self.assertEqual(selected["other_candidates"],[self.a,self.c])
        self.assertEqual(selected["independently_supported_comparators"],[self.a])
        self.assertEqual(selected["interpretation"],"partial_local_discriminator_not_elimination")
        # Equal strict profiles keep the incumbent even with different targets.
        equal=action("C",self.c,"M")
        base=advice_decision("ask",[equal,probe],2)
        typed=advice_decision("ask",[equal,probe],2,candidate_state={"candidate_sets":self.population})
        self.assertEqual(typed["selected"],base["selected"])
        protected=replace(coverage,decision_groups=coverage.read_groups)
        typed=advice_decision("ask",[protected,probe],2,candidate_state={"candidate_sets":self.population})
        self.assertEqual(typed["selected"],protected.signature)

    def test_prerequisite_unknown_and_wrong_scope_keep_ordinary_admission_without_priority(self):
        incumbent=ordinary_action("A","outside","M")
        for check in (action("B",self.b,"M",kind="prerequisite_context"),
                      ordinary_action("B",self.b,"M"),
                      action("B",self.b,"M",scope=("different-incident",*TEST_SCOPE[1:])),
                      replace(action("B",self.b,"M"),evidence_refs=(6,))):
            with self.subTest(capabilities=check.candidate_read_capabilities):
                decision=advice_decision("ask",[incumbent,check],2,
                                  candidate_state={"candidate_sets":self.population})
                self.assertEqual(decision["selected"],incumbent.signature)
                self.assertEqual(decision["candidate_value_priority"]["nway_test_opportunities"][check.signature],[])
                self.assertTrue(any(p["signature"]==check.signature and p["calls"]==1
                                    for p in decision["nominal_plans"]))
                only=advice_decision("ask",[check],1,candidate_state={"candidate_sets":self.population})
                self.assertEqual(only["selected"],check.signature)
                self.assertFalse(only["candidate_value_priority"]["changed"])

    def test_conjunctive_batch_requires_complete_declarations_not_quota(self):
        x,y=(Check("validator_read",tool,{}).signature for tool in ("X","Y"))
        first=action("X",self.b,"M",[x,y])
        second=action("Y",self.b,"M",[x,y])
        self.assertEqual(nway_tests(first,[first,second],0,self.population),
                         nway_tests(first,[first,second],2,self.population))
        self.assertEqual(nway_tests(first,[first],2,self.population),[])
        self.assertEqual(nway_tests(first,[first,second],2,self.population)[0]["batch"],sorted([x,y]))
        coverage=action("A","outside","M")
        plan1=advice_decision("ask",[coverage,first,second],1,
                              candidate_state={"candidate_sets":self.population})
        plan2=advice_decision("ask",[coverage,first,second],2,
                              candidate_state={"candidate_sets":self.population})
        self.assertEqual(plan1,plan2)
        self.assertEqual(advice_decision("ask",[coverage,first,second],0,
                          candidate_state={"candidate_sets":self.population}),plan2)
        self.assertIn(plan2["selected"],[x,y])
        self.assertEqual(plan2["candidate_value_priority"]["selected_nway_tests"][0]["batch"],sorted([x,y]))
        # A missing declaration on one member cannot be made feasible by a
        # different singleton check or nominal coverage.
        ordinary=action("Y",self.c,"L")
        contextual=replace(second,candidate_read_capabilities=(replace(
            second.candidate_read_capabilities[0],kind="prerequisite_context"),))
        self.assertEqual(nway_tests(first,[first,ordinary],2,self.population),[])
        self.assertEqual(nway_tests(first,[first,contextual],2,self.population),[])
        nominal=advice_decision("ask",[coverage,first,contextual],2,
                                candidate_state={"candidate_sets":self.population})
        self.assertEqual(nominal["selected"],coverage.signature)
        self.assertFalse(nominal["candidate_value_priority"]["changed"])

    def test_context_only_aggregate_cohort_never_promotes_action(self):
        q=dict(goal="explain_network_scope_and_mechanism",basis_refs=[1],window="interval",
            latency_scopes=["app/demo"],placement=dict(basis_refs=[2]),
            node_comparison=dict(origins={"node/signal":["tcp_retransmission"],"node/place":["placement_of:app/demo"]},
                     mechanisms_to_compare=["node_network_delay","node_network_packet_loss"]))
        group,=build_sets(self.ledger,{},[q])["sets"]
        self.assertEqual(group["kind"],"aggregate_context")
        self.assertEqual(len(group["members"]),5)
        self.assertTrue(all(x["status"]=="aggregate_context_only" for x in group["members"]))
        check=action("Probe","node_network_delay@node/signal","M")
        self.assertEqual(nway_tests(check,[check],3,{"sets":[group]}),[])


class ConnectivityProvenanceTests(unittest.TestCase):
    def test_original_snapshot_cache_miss_and_cached_failure_have_same_return(self):
        script=(
            "import sys,json;sys.path.insert(0,sys.argv[1]);from tools.snapshot import KubernetesTools;"
            "x=KubernetesTools.__new__(KubernetesTools);x.connectivity_services={'example'};x.tool_cache={};"
            "args=dict(namespace='test',service_name='example',port=81);"
            "missing=x.CheckServiceConnectivity(**args);"
            "key='CheckServiceConnectivity:'+json.dumps(args,separators=(',',':'));"
            "x.tool_cache[key]='Connection failed';"
            "cached=x.CheckServiceConnectivity(**args);"
            "print(json.dumps([missing,cached]))")
        p=subprocess.run([sys.executable,"-c",script,str(ROOT/"agents/cloudops_skill_agent")],
                         text=True,capture_output=True,check=True)
        self.assertEqual(json.loads(p.stdout.strip().splitlines()[-1]),["Connection failed"]*2)

    def test_ambiguous_return_not_used_as_candidate_anchor(self):
        from cdea_online_state import OnlineLedger
        from test_asrs_code_defect import add
        ledger=OnlineLedger("scope")
        add(ledger,"CheckServiceConnectivity",dict(namespace="scope",service_name="demo",port=81),"Connection failed")
        self.assertEqual(ledger.actions[0]["measurement_provenance"],"uncaptured_or_failed_indistinguishable")
        self.assertNotIn(1,usable_refs(ledger))
        self.assertEqual(connectivity_readback(ledger.entries[0],"200"),"capture_provenance_not_exposed")
        self.assertFalse(ledger.state["candidate_sets"]["sets"])
