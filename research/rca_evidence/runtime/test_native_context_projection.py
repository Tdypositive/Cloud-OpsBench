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


if __name__=="__main__":
    unittest.main()
