import hashlib
import json
import unittest
from types import SimpleNamespace as NS
from semantic_fact_shadow import SemanticShadow, visible_receipts
from semantic_fact_proposals import MARKER
from native_baseline import ROOT


class Ledger:
    def __init__(self):
        self.entries=[]
        self.raws={}
    def add(self,ref,raw,status="observed"):
        self.raws[ref]=raw
        self.entries.append(dict(step=ref,tool="Read",args={"object":"sample"},
            status=status,error=None,observation_sha256=hashlib.sha256(raw.encode()).hexdigest()))
    def raw(self,ref):
        return self.raws[ref]


def step(ref,raw):
    return NS(step_id=ref, action_type="tool",error=None,action_name="Read",
              action_input={"object":"sample"},observation=raw)


class ShadowTests(unittest.TestCase):
    def setUp(self):
        self.ledger=Ledger()
        self.ledger.add(1,"timeout = 100")
        self.ledger.add(2,"timeout = 100")
        self.ledger.add(-1,"actual response slow")
        self.ledger.add(-2,"not delivered")
        self.ledger.add(3,"not yet visible")
        self.history=[step(1,"timeout = 100"),step(2,"identical to Step 1")]
        self.automatic=[dict(ref=-1,tool="Read",arguments={"object":"sample"},observation="actual response slow")]

    def test_exact_visibility(self):
        self.assertEqual(set(visible_receipts(self.ledger,self.history,self.automatic)),{1,-1})

    def test_changed_scope_not_visible(self):
        self.history[0].action_input={"object":"other"}
        self.assertEqual(set(visible_receipts(self.ledger,self.history,self.automatic)),{-1})

    def test_real_parser_and_frozen_prefix(self):
        # Load the unchanged native parser in the repository's normal native
        # import context, not a simplified replacement parser.
        import subprocess,sys
        script=(
            "import sys,json;sys.path.insert(0,sys.argv[1]);"
            "from runtime.core import OutputParser;"
            "p=OutputParser().parse(sys.stdin.read());print(json.dumps(p))")
        native=ROOT/"agents/cloudops_skill_agent"
        class Parser:
            def parse(self,text):
                p=subprocess.run([sys.executable,"-c",script,str(native)],input=text,
                                 text=True,capture_output=True,check=True)
                return json.loads(p.stdout)
        shadow=SemanticShadow(Parser())
        shadow.capture(4,"delivered prompt",self.ledger,self.history,self.automatic)
        self.ledger.add(4,"future")
        rows=[dict(object="sample",mechanism="timeout",interpretation="possible configuration",
                   condition="M",direction="supports",citations=[dict(ref=r,quote=q)])
              for r,q in [(1,"timeout = 100"),(-1,"actual response slow"),(4,"future")]]
        output="Thought: inspect.\n"+MARKER+json.dumps(rows)+"\nAction: Read\nAction Input: {}"
        parsed=shadow.parser.parse(output)
        self.assertEqual(parsed["action_name"],"Read")
        self.assertEqual(parsed["action_input"],{})
        shadow.consume(NS(step_id=4,prompt="delivered prompt",raw_model_output=output))
        record=shadow.export()
        frame=record["frames"][0]
        self.assertEqual(len(frame["proposals"]),2)
        self.assertEqual(frame["rejected"],["unbound_citation"])
        self.assertFalse(record["decision_authority"])
        self.assertEqual(next(iter(record["candidates"].values()))["verdicts"]["M"],"unknown")

        compact=MARKER+json.dumps([["sample","timeout","M","supports",-1,"actual response slow","unknown cause"]])
        output="Thought: inspect.\n"+compact+"\nAction: Read\nAction Input: {}"
        shadow.capture(5,"next",self.ledger,self.history,self.automatic)
        frame=shadow.consume(NS(step_id=5,prompt="next",raw_model_output=output))
        self.assertEqual(len(frame["proposals"]),1)
        self.assertEqual(shadow.parser.parse(output)["action_name"],"Read")

    def test_prompt_mismatch(self):
        shadow=SemanticShadow(NS(parse=lambda t:{}))
        shadow.capture(4,"delivered",self.ledger,self.history,self.automatic)
        with self.assertRaises(ValueError):
            shadow.consume(NS(step_id=4,prompt="different",raw_model_output=""))


if __name__ == "__main__":
    unittest.main()
