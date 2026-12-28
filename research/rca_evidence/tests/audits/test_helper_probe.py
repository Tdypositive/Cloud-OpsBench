import unittest
from helper_probe import abnormal_pod,helper


class Probe(unittest.TestCase):
    header="NAME READY STATUS RESTARTS AGE LABELS\n"
    row="a-1 1/2 CrashLoopBackOff 4 (3s ago) 2m app=books,env=prod"

    def test_exact_label(self):
        self.assertEqual(abnormal_pod(self.header+self.row,"books"),"a-1")
        self.assertIsNone(abnormal_pod(self.header+self.row,"a"))

    def test_conflicts(self):
        for text in (self.row+",app=other",self.row+"\n"+self.row.replace("a-1","a-2"),
                     self.row.replace("CrashLoopBackOff","Running")):
            self.assertIsNone(abnormal_pod(self.header+text,"books"))

    def test_file_scope(self):
        paths=["api.go","index_io.go","other/index_extra.go"]
        self.assertEqual(helper("api.go",paths,["readIndex"]),("index_io.go","readIndex"))
        self.assertIsNone(helper("api.go",paths+["index_tools.go"],["readIndex"]))

    def test_no_guess(self):
        self.assertIsNone(helper("api.go",["api.go","index.go"],["fetchPage"]))
