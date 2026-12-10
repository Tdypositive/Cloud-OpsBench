"""Lossless projection: preserve originals, distinct observations and conflicts."""
from dataclasses import dataclass
import unittest
from native_context_projection import project_state


@dataclass
class Step:
    step_id:int
    observation:str
    action_type:str="tool"
    action_name:str="GetSourceCode"
    action_input:dict=None
    error:str|None=None
    thought:str="reason"


@dataclass
class State:
    history:list


class ProjectionTests(unittest.TestCase):
    def test_reference_preserves_original_trace_and_action(self):
        raw="exact source text\n"*200
        args={"app_name":"service","file_path":"file.py"}
        a,b=Step(1,raw,action_input=args),Step(2,raw,action_input=args)
        state=State([a,b])
        view,refs=project_state(state)
        self.assertIsNot(view,state)
        self.assertIs(view.history[0],a)
        self.assertEqual(state.history,[a,b])
        self.assertEqual(b.observation,raw)
        self.assertEqual(view.history[1].action_input,args)
        self.assertEqual(view.history[1].thought,b.thought)
        self.assertIn("Step 1",view.history[1].observation)
        self.assertEqual(len(refs),1)
        self.assertEqual(refs[0]["removed_chars"],len(raw)-len(view.history[1].observation))

    def test_conflicts_distinct_scope_and_errors_not_projected(self):
        raw="original\n"*100
        args={"app_name":"app","file_path":"a.py"}
        state=State([Step(1,raw,action_input=args),Step(2,raw,action_input=args),
                     Step(3,"conflicting",action_input=args),
                     Step(4,raw,action_input={"app_name":"app","file_path":"b.py"}),
                     Step(5,raw,action_input=args,error="failure")])
        view,refs=project_state(state)
        self.assertIs(view,state)
        self.assertEqual(refs,[])

    def test_verified_reuse_is_not_rendered_as_action_and_older_thought_is_compact(self):
        from native_context_projection import project_reuse_history
        from test_native_receipt_reuse import Ledger
        ledger=Ledger()
        raw="complete source\n"*100
        ledger.add(-1,raw)
        e=ledger.entries[0]
        args={"source_step":-1,"requested_tool":e["tool"],"requested_arguments":e["args"],
              "observation_sha256":e["observation_sha256"]}
        history=[Step(1,"reference",action_type="internal",action_name="ReuseObservation",
                      action_input=args,thought="old reasoning"*100),
                 Step(2,"reference",action_type="internal",action_name="ReuseObservation",
                      action_input=args,thought="latest reasoning"),
                 Step(3,"distinct observation",action_input={"app_name":"other"})]
        view,refs=project_state(State(history),ledger)
        self.assertEqual(len(refs),2)
        self.assertTrue(all(s.action_type=="receipt_reference" for s in view.history[:2]))
        self.assertIsNone(view.history[0].thought)
        self.assertEqual(view.history[1].thought,"latest reasoning")
        self.assertEqual(history[0].thought,"old reasoning"*100)
        self.assertEqual(history[0].action_type,"internal")
        self.assertIs(view.history[2],history[2])
        self.assertEqual(ledger.raw(-1),raw)
        ledger.add(-2,"conflict")
        self.assertEqual(project_reuse_history(history,ledger),(history,[]))

    def test_aggregate_only_validated_references_preserve_other_steps(self):
        from test_native_receipt_reuse import Ledger
        ledger=Ledger()
        ledger.add(-1,"raw source\n"*100)
        e=ledger.entries[0]
        args={"source_step":-1,"requested_tool":e["tool"],"requested_arguments":e["args"],
              "observation_sha256":e["observation_sha256"]}
        history=[Step(1,"reference",action_type="internal",action_name="ReuseObservation",
                      action_input=args,thought="old"),
                 Step(2,"distinct",action_input={"app_name":"different"}),
                 Step(3,"error",action_type="internal",action_name="ReuseObservation",
                      action_input=args,error="failed"),
                 Step(4,"reference",action_type="internal",action_name="ReuseObservation",
                      action_input=args,thought="latest")]
        state=State(history)
        view,refs=project_state(state,ledger,aggregate_reuses=True)
        self.assertEqual([s.step_id for s in view.history],[2,3,4])
        self.assertEqual(len(refs),2)
        self.assertIs(view.history[0],history[1])
        self.assertIs(view.history[1],history[2])
        self.assertIn("2 verified no-op reads",view.history[2].observation)
        self.assertEqual(view.history[2].thought,"latest")
        self.assertEqual(len(state.history),4)
        ledger.add(-2,"conflicting return")
        view,refs=project_state(state,ledger,aggregate_reuses=True)
        self.assertIs(view,state)
        self.assertEqual(refs,[])

    def test_short_unknown_and_internal_not_projected(self):
        args={}
        state=State([Step(1,"No recent logs found for app",action_input=args),
                     Step(2,"No recent logs found for app",action_input=args),
                     Step(3,"ok",action_input=args),Step(4,"ok",action_input=args),
                     Step(5,"long"*200,action_type="internal",action_input=args),
                     Step(6,"long"*200,action_type="internal",action_input=args)])
        view,refs=project_state(state)
        self.assertIs(view,state)
        self.assertFalse(refs)


class ExactThoughtProjectionTests(unittest.TestCase):
    def test_same_text_only_preserves_all_observations_and_original_state(self):
        raw="identical model reasoning with detailed considerations. "*20
        history=[Step(1,"first evidence",action_input={"app_name":"a"},thought=raw),
                 Step(2,"second evidence",action_input={"app_name":"b"},thought=raw),
                 Step(3,"third evidence",action_input={"app_name":"c"},thought=raw+" changed"),
                 Step(4,"failed evidence",action_input={"app_name":"d"},thought=raw,error="failed")]
        state=State(history)
        view,refs=project_state(state,compact_identical_thoughts=True)
        self.assertEqual(len(refs),1)
        self.assertEqual(refs[0]["kind"],"identical_thought_reference")
        self.assertEqual(refs[0]["source_step"],1)
        self.assertEqual(view.history[0].thought,raw)
        self.assertIn("Step 1",view.history[1].thought)
        self.assertEqual(view.history[2].thought,raw+" changed")
        self.assertEqual(view.history[3].thought,raw)
        self.assertEqual([s.observation for s in view.history],[s.observation for s in history])
        self.assertEqual([s.action_input for s in view.history],[s.action_input for s in history])
        self.assertEqual([s.error for s in view.history],[s.error for s in history])
        self.assertEqual(history[1].thought,raw)
        self.assertEqual(refs[0]["removed_chars"],len(raw)-len(view.history[1].thought))

    def test_short_different_and_failed_reference_not_used(self):
        raw="long reasoning "*100
        history=[Step(1,"failed",action_input={},thought=raw,error="failed"),
                 Step(2,"observed",action_input={},thought=raw),
                 Step(3,"short",action_input={},thought="brief"),
                 Step(4,"another",action_input={},thought="brief"),
                 Step(5,"different",action_input={},thought=raw+" ")]
        state=State(history)
        view,refs=project_state(state,compact_identical_thoughts=True)
        self.assertIs(view,state)
        self.assertEqual(refs,[])

    def test_aggregation_never_references_an_omitted_thought(self):
        from test_native_receipt_reuse import Ledger
        ledger=Ledger()
        ledger.add(-1,"complete source\n"*100)
        e=ledger.entries[0]
        args={"source_step":-1,"requested_tool":e["tool"],"requested_arguments":e["args"],
              "observation_sha256":e["observation_sha256"]}
        raw="repeated reasoning about the exact same receipt "*50
        history=[Step(1,"reuse",action_type="internal",action_name="ReuseObservation",action_input=args,thought=raw),
                 Step(2,"reuse",action_type="internal",action_name="ReuseObservation",action_input=args,thought=raw),
                 Step(3,"new receipt",action_input={"app_name":"other"},thought=raw)]
        state=State(history)
        view,refs=project_state(state,ledger,aggregate_reuses=True,compact_identical_thoughts=True)
        self.assertEqual([s.step_id for s in view.history],[2,3])
        self.assertEqual(view.history[0].thought,raw)
        thought_refs=[r for r in refs if r.get("kind")=="identical_thought_reference"]
        self.assertEqual(len(thought_refs),1)
        self.assertEqual(thought_refs[0]["source_step"],2)
        self.assertIn("Step 2",view.history[1].thought)
        self.assertEqual(history[0].thought,raw)
        self.assertEqual(history[2].thought,raw)
        self.assertEqual(ledger.raw(-1),"complete source\n"*100)


if __name__=="__main__":
    unittest.main()
