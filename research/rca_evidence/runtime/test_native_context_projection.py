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
