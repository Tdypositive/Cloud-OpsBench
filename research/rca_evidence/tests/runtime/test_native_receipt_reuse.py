"""Provider-free tests of snapshot receipt identity and native read accounting."""
from dataclasses import dataclass,replace
from hashlib import sha256
from types import SimpleNamespace
import unittest
from pydantic import BaseModel
from native_receipt_reuse import reusable_receipt,NativeReceiptReuse,verify_reuse


class Args(BaseModel):
    app_name:str
    file_path:str


class Ledger:
    namespace="boutique"
    def __init__(self):
        self.entries=[]
        self.values={}
    def add(self,ref,raw,args=None,status="observed",tool="GetSourceCode"):
        args=args or {"app_name":"example","file_path":"file.py"}
        self.values[ref]=raw
        self.entries.append({"step":ref,"tool":tool,"args":args,"status":status,
                             "error":None,"observation_sha256":sha256(raw.encode()).hexdigest()})
    def raw(self,ref):
        return self.values[ref]


@dataclass
class Step:
    step_id:int
    action_name:str
    action_input:dict
    action_type:str="tool"
    observation:str=""
    error:str|None=None


class ReceiptTest(unittest.TestCase):
    def setUp(self):
        self.ledger=Ledger()
        self.args={"app_name":"example","file_path":"file.py"}
        self.registry={"GetSourceCode":SimpleNamespace(args_schema=Args)}
        self.raw="original source\n"*100

    def test_same_identity_not_different_arguments(self):
        self.ledger.add(1,self.raw)
        self.assertEqual(reusable_receipt(self.ledger,self.registry,"GetSourceCode",self.args)["step"],1)
        self.assertIsNone(reusable_receipt(self.ledger,self.registry,"GetSourceCode",dict(self.args,file_path="other.py")))
        self.assertIsNone(reusable_receipt(self.ledger,self.registry,"GetSourceCode",dict(self.args,extra=1)))
        self.assertIsNone(reusable_receipt(self.ledger,self.registry,"GetAlerts",{}))

    def test_unknown_conflicting_and_modified_not_reused(self):
        self.ledger.add(1,self.raw,status="unknown")
        self.assertIsNone(reusable_receipt(self.ledger,self.registry,"GetSourceCode",self.args))
        self.ledger.entries.clear()
        self.ledger.add(1,self.raw)
        self.ledger.add(2,"different")
        self.assertIsNone(reusable_receipt(self.ledger,self.registry,"GetSourceCode",self.args))
        self.ledger.entries.pop()
        self.ledger.values[1]="changed"
        self.assertIsNone(reusable_receipt(self.ledger,self.registry,"GetSourceCode",self.args))

    def test_reuse_no_executor_no_new_evidence(self):
        self.ledger.add(1,self.raw)
        calls=[]
        hooks=SimpleNamespace(after_action=lambda s,t: calls.append("append"),
                              before_action=lambda s,n,a:(n,a))
        executor=SimpleNamespace(execute=lambda n,a:calls.append("execute"))
        reuse=NativeReceiptReuse(executor,self.ledger,self.registry,hooks)
        reply=reuse.execute("GetSourceCode",self.args)
        step=reuse.after_action(None,Step(2,"GetSourceCode",self.args,observation=reply["observation"]))
        self.assertEqual(calls,[])
        self.assertEqual(len(self.ledger.entries),1)
        self.assertEqual(step.action_type,"internal")
        self.assertEqual(step.action_name,"ReuseObservation")
        self.assertEqual(step.action_input["source_step"],1)
        self.assertNotIn(self.raw,step.observation)
        trace={"steps":[{"step_id":1,"action_type":"tool","action_name":"GetSourceCode","observation":self.raw},
                        dict(step.__dict__,prompt="Step 1\nObservation: "+self.raw)]}
        self.assertEqual(verify_reuse(trace,self.ledger.entries,1,cdea=True),1)
        with self.assertRaises(ValueError):
            verify_reuse(trace,self.ledger.entries,1,cdea=False)
        trace["steps"][1]["prompt"]="missing original"
        with self.assertRaises(ValueError):
            verify_reuse(trace,self.ledger.entries,1,cdea=True)

    def test_stall_warning_does_not_end_diagnosis(self):
        self.ledger.add(1,self.raw)
        hooks=SimpleNamespace(after_action=lambda s,t:t,before_action=lambda s,n,a:(n,a))
        def unexpected(*args):
            raise AssertionError("Duplicate read must not execute")
        reuse=NativeReceiptReuse(SimpleNamespace(execute=unexpected),self.ledger,self.registry,hooks)
        state=SimpleNamespace(finished=False,stop_reason=None)
        for i in range(4):
            reply=reuse.execute("GetSourceCode",self.args)
            step=reuse.after_action(state,Step(i+2,"GetSourceCode",self.args,observation=reply["observation"]))
            self.assertEqual(step.action_type,"internal")
            self.assertFalse(state.finished)
            self.assertNotIn("loop_termination",step.action_input)
            self.assertEqual(step.action_input.get("stagnation_warning",False),i==3)
        self.assertIsNone(state.stop_reason)
        self.assertEqual(len(self.ledger.entries),1)

    def test_fresh_evidence_resets_reuse_streak(self):
        self.ledger.add(1,self.raw)
        hooks=SimpleNamespace(after_action=lambda s,t:t,before_action=lambda s,n,a:(n,a))
        reuse=NativeReceiptReuse(SimpleNamespace(execute=lambda *a:None),self.ledger,self.registry,hooks)
        state=SimpleNamespace(finished=False,stop_reason=None)
        for i in range(3):
            reply=reuse.execute("GetSourceCode",self.args)
            reuse.after_action(state,Step(i+2,"GetSourceCode",self.args,observation=reply["observation"]))
        self.ledger.add(5,"new source",args=dict(self.args,file_path="other.py"))
        reply=reuse.execute("GetSourceCode",self.args)
        step=reuse.after_action(state,Step(6,"GetSourceCode",self.args,observation=reply["observation"]))
        self.assertFalse(state.finished)
        self.assertEqual(step.action_input["consecutive_reuses"],1)

    def test_automatic_receipt_reuse(self):
        import json
        self.ledger.add(-1,self.raw)
        e=self.ledger.entries[0]
        row={"requested_tool":e["tool"],"requested_arguments":e["args"],
             "source_step":-1,"observation_sha256":e["observation_sha256"]}
        trace={"steps":[{"step_id":1,"action_type":"internal","action_name":"ReuseObservation",
                        "action_input":row,"prompt":"## Recorded CDEA automatic observations\n"+
                        json.dumps([{"ref":-1,"tool":e["tool"],"arguments":e["args"],"observation":self.raw}])}]}
        self.assertEqual(verify_reuse(trace,self.ledger.entries,1,cdea=True),1)
        trace["steps"][0]["prompt"]="unavailable"
        with self.assertRaises(ValueError):
            verify_reuse(trace,self.ledger.entries,1,cdea=True)


if __name__=="__main__":
    unittest.main()
