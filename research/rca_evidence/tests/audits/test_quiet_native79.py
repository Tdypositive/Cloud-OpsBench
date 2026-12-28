import io
import tarfile
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

from branch_ledger import Denied
from quiet_native79_score import compare, first_difference, request_id, unpack


class NativeTraceTest(unittest.TestCase):
    def test_identical_and_terminal_prefix(self):
        self.assertIsNone(first_difference(["a"],["a"]))
        self.assertEqual(first_difference(["a"],["a","b"]),2)
        self.assertEqual(first_difference(["a","c"],["a","b"]),2)

    def test_action_and_observation_are_different_questions(self):
        step=dict(prompt="p",raw_model_output="x",action_type="tool",
                  action_name="Read",action_input={"wide":True},observation="v")
        other=dict(step,raw_model_output="y",action_input={})
        diff=compare([step],[other])
        self.assertEqual(diff["first_text"],1)
        self.assertEqual(diff["first_tool_args"],1)
        self.assertIsNone(diff["first_tool_receipt"])
        with self.assertRaises(Denied):
            compare([step],[dict(step,prompt="changed")])

    def test_request_identity(self):
        settings=dict(model="fixture",temperature=0,settings=dict(diagnostic_tokens=4096))
        def key(i,p):
            return request_id("1","x",i,"s",settings,p,"native_cdea")
        self.assertNotEqual(key(4,"before"),request_id("1","x",4,"s",settings,"before","native_baseline"))
        self.assertNotEqual(key(4,"before"),key(4,"after"))
        self.assertNotEqual(key(4,"before"),key(5,"before"))

    def test_only_regular_members_in_run(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            for i,name in enumerate(("v2-run/sub/data","other/file","v2-run/../escape")):
                file=root/"data.tar.gz"
                with tarfile.open(file,"w:gz") as ar:
                    entry=tarfile.TarInfo(name)
                    entry.size=1
                    ar.addfile(entry,io.BytesIO(b"x"))
                if not i:
                    self.assertEqual((unpack(file,root)/"sub/data").read_bytes(),b"x")
                else:
                    with self.assertRaises(Denied):
                        unpack(file,root)
