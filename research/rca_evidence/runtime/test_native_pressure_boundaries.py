"""Combinatorial and long-history pressure tests, independent of labels/LLMs."""
from dataclasses import replace
from itertools import product
from types import SimpleNamespace
import unittest

from asrs_decision import Finding
from asrs_semantic_stop import assess_semantic_stop
from code_semantic_review import validate_response
import test_code_semantic_review as fixture
from native_context_projection import project_state
from native_progress import NativeProgress
import test_native_context_projection as projection_fixture
import test_native_receipt_reuse as reuse_fixture


class StopBoundaryPressure(unittest.TestCase):
    def test_all_condition_states_and_remaining_review_budgets(self):
        f=fixture.CodeReviewTest()
        f.setUp()
        f.positive_effect()
        candidate,info,prepared=f.evaluated()
        packet=prepared["packet"]
        review=validate_response(packet,f.response(packet))
        self.assertIsNotNone(review)
        yes=candidate.binding
        unknown=Finding()
        no=Finding(negative=frozenset({99}))
        conflict=Finding(source_conflicts=frozenset({99}))
        states=(yes,unknown,no,conflict)
        gate={"decision":"abstain","terminal_status":"stalled","acceptance_policy":"observable_sufficient",
              "observable_competition":{"positive_or_unassessed_read_rivals":[],"pending_discriminative_reads":[]}}
        count=0
        for findings in product(states,repeat=4):
            c=replace(candidate,binding=findings[0],mechanism=findings[1],linkage=findings[2],exclusion=findings[3])
            for fresh,budget in product((True,False),(0,1,2)):
                result=assess_semantic_stop(f.ledger,c,info,gate,{"selected":None},review,
                    draft_fresh=fresh,remaining_models=budget)
                expected=findings[0]==yes and all(x in (yes,unknown) for x in findings) and budget>=(1 if fresh else 2)
                self.assertEqual(result["decision"]=="eligible_for_experimental_review",expected)
                self.assertFalse(result["native_acceptance_authorized"])
                count+=1
        self.assertEqual(count,1536)

    def test_every_combination_of_competing_and_pending_obligations(self):
        f=fixture.CodeReviewTest()
        f.setUp()
        f.positive_effect()
        c,i,p=f.evaluated()
        review=validate_response(p["packet"],f.response(p["packet"]))
        for material,conflict,pending,unassessed,read,budget in product((False,True),repeat=6):
            gate={"decision":"abstain","terminal_status":"stalled","acceptance_policy":"observable_sufficient",
                  "material_rivals":["rival"] if material else [],
                  "conflicting_candidates":["rival"] if conflict else [],
                  "observable_competition":{"positive_or_unassessed_read_rivals":["rival"] if unassessed else [],
                      "pending_discriminative_reads":["rival"] if pending else []},
                  "blocked_by":"budget" if budget else None}
            result=assess_semantic_stop(f.ledger,c,i,gate,{"selected":"read" if read else None},review,
                draft_fresh=True,remaining_models=1)
            self.assertEqual(result["decision"]=="eligible_for_experimental_review",
                not any((material,conflict,pending,unassessed,read,budget)))
            self.assertFalse(result["native_acceptance_authorized"])


class LongHistoryPressure(unittest.TestCase):
    def test_200_alternating_reuses_keep_raw_receipts_and_latest_thoughts(self):
        ledger=reuse_fixture.Ledger()
        ledger.add(-1,"first actual observation\n"*400,{"app_name":"example","file_path":"a.py"})
        ledger.add(-2,"second actual observation\n"*400,{"app_name":"example","file_path":"b.py"})
        history=[]
        state=projection_fixture.State(history)
        progress=NativeProgress()
        self.assertIsNone(progress.update(state,ledger))
        for i in range(200):
            e=ledger.entries[i%2]
            args={"source_step":e["step"],"requested_tool":e["tool"],"requested_arguments":e["args"],
                  "observation_sha256":e["observation_sha256"]}
            history.append(projection_fixture.Step(i+1,"reference",action_type="internal",action_name="ReuseObservation",
                action_input=args,thought=("Repeated inspection rationale "+str(i)+" ")*50))
            warning=progress.update(state,ledger)
            if i>=5:
                self.assertEqual(warning,"extended_investigation_without_new_evidence")
        view,refs=project_state(state,ledger)
        self.assertEqual(len(refs),200)
        self.assertEqual(sum(bool(s.thought) for s in view.history),2)
        self.assertEqual([s.thought for s in view.history[-2:]],[s.thought for s in history[-2:]])
        self.assertEqual(sum(bool(s.thought) for s in history),200)
        self.assertEqual(len(ledger.entries),2)
        compact,compact_refs=project_state(state,ledger,aggregate_reuses=True)
        self.assertEqual(len(compact.history),2)
        self.assertEqual(len(compact_refs),200)
        self.assertTrue(all("100 verified no-op reads" in s.observation for s in compact.history))
        self.assertEqual(len(state.history),200)
        self.assertTrue(all(s.action_type=="receipt_reference" for s in view.history))
        self.assertTrue(all(s.action_type=="internal" for s in history))
        for e in ledger.entries:
            self.assertIn("actual observation",ledger.raw(e["step"]))
        # A conflicting raw receipt is not silently projected away.
        ledger.add(-3,"different return",{"app_name":"example","file_path":"a.py"})
        projected,changes=project_state(state,ledger)
        self.assertEqual(len(changes),100)
        self.assertTrue(all(projected.history[i].action_type=="internal" for i in range(0,200,2)))


class RecoveryFrontierPressure(unittest.TestCase):
    def test_frontier_does_not_dispatch_or_offer_incomplete_speculative_batches(self):
        import json
        from unittest.mock import Mock,patch
        from cdea_actions import Check
        from native_cdea_acquisition import NativeCDEA
        tools=Mock()
        tools.remaining=2
        ledger=SimpleNamespace(entries=[],namespace="example")
        acq=NativeCDEA(ledger,tools,{},None,{})
        a=Check("semantic_comparison_input","GetSourceCode",{"app_name":"example","file_path":"a.py"})
        b=Check("semantic_comparison_input","GetSourceCode",{"app_name":"example","file_path":"b.py"})
        group=frozenset((a.signature,b.signature))
        a,b=[replace(c,read_groups=((group,group),),evidence_refs=(1,)) for c in (a,b)]
        missing=frozenset({"unavailable","present"})
        orphan=Check("semantic_comparison_input","GetAlerts",{},read_groups=((missing,missing),),evidence_refs=(1,))
        speculative=Check("performance_workload_discovery","DescribeResource",{},evidence_refs=(1,))
        with patch.object(acq,"_plan",return_value=(("test",[a,b,orphan,speculative],[1]),0)) as plan:
            def read():
                return json.loads(acq.recovery_frontier().rsplit("\n",1)[1])
            rows=read()["admitted_options"]
            self.assertEqual({r["arguments"]["file_path"] for r in rows},{"a.py","b.py"})
            self.assertTrue(all(r["minimum_batch_reads"]==2 and r["basis_refs"]==[1] for r in rows))
            self.assertEqual(read()["admitted_options"],rows)
            self.assertEqual(plan.call_count,1)
            tools.remaining=1
            self.assertEqual(read()["admitted_options"],[])
            self.assertEqual(plan.call_count,2)
            tools.remaining=0
            self.assertEqual(read()["admitted_options"],[])
            self.assertEqual(plan.call_count,2)
        tools.execute.assert_not_called()
        self.assertEqual(acq.records,[])

if __name__=="__main__":
    unittest.main()
