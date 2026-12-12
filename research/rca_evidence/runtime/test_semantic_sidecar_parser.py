import json
import subprocess
import sys
import unittest
from native_baseline import ROOT


class SidecarParserTests(unittest.TestCase):
    def test_actual_original_parser_and_adapter_boundaries(self):
        script=r'''
import sys,json
sys.path.insert(0,sys.argv[1])
sys.path.insert(0,sys.argv[2])
from runtime.core import OutputParser
from semantic_sidecar_parser import SemanticSidecarParser
native=OutputParser()
parser=SemanticSidecarParser(native)
valid="Thought: inspect.\nAction: Read\nAction Input: {\"name\":\"sample\"}"
tail="\nEvidence-Proposals: []"
assert parser.parse(valid)==native.parse(valid)
assert native.parse(valid+tail)["type"]=="invalid"
parsed=parser.parse(valid+tail)
assert parsed.pop("semantic_tail")=="Evidence-Proposals: []"
assert parsed==native.parse(valid)
for malformed in (
    valid+"\nEvidence-Proposals: {}",
    valid+"\nEvidence-Proposals: [",
    valid+tail+"\nextra text",
    valid+tail+tail,
    valid.replace("Action: Read","Action: Read\nAction: Other")+tail,
    valid.replace("Action: Read","**Action:** Other\nAction: Read")+tail,
    valid.replace('{"name":"sample"}','{"name":')+tail,
    valid.replace("Thought: inspect.","")+tail,
    valid+"\nOther: content"+tail,
):
    assert parser.parse(malformed)==native.parse(malformed),malformed
submit="Thought: inspect.\nAction: Submit\nAction Input: {}"
p=parser.parse(submit+tail)
assert p["action_name"]=="Submit" and p["action_input"]=={}
assert parser.validate_submit_payload(p["action_input"])==native.validate_submit_payload({})
assert parser.validate_submit_payload({}) is not None
print(json.dumps({"strict_terminal_sidecar_only":True,"native_submit_validation":True}))
'''
        result=subprocess.run([sys.executable,"-c",script,str(ROOT/"agents/cloudops_skill_agent"),
                               str(ROOT/"research/rca_evidence/runtime")],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(json.loads(result.stdout)["strict_terminal_sidecar_only"])
