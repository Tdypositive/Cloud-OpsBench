import unittest
from source_polling import polling_context


class PollingTests(unittest.TestCase):
    def probe(self, text, path="example.go"):
        return polling_context([dict(ref=-4,path=path,text=text)])

    def test_guard_in_body(self):
        h=self.probe("func f(){\n for {\n if time.Since(begin) >= timeout {break}\n }\n}")
        self.assertEqual(h["clock_polling_review"]["locations"],
                         [dict(ref=-4,line_start=2,line_end=4)])

    def test_header(self):
        self.assertTrue(self.probe("for time.Now().Sub(t) < 2*time.Second {}"))

    def test_nonempty_and_waiting(self):
        for stmt in ("time.Sleep(delay)", "work()", "<-done", "select {}", "n++"):
            self.assertFalse(self.probe("for { "+stmt+"\nif time.Since(t)>limit {break} }"))

    def test_comments_and_quoted(self):
        snippet="for time.Since(t)<limit {}"
        for left,right in [("//",""),("/*","*/"),('"','"'),(chr(96),chr(96)),("/*","")]:
            self.assertFalse(self.probe(left+snippet+right))

    def test_scope_and_bound(self):
        snippet="for time.Since(t)<limit {}\n"
        self.assertFalse(self.probe(snippet,"x.txt"))
        self.assertEqual(len(self.probe(snippet*7)["clock_polling_review"]["locations"]),4)

    def test_no_exit_or_unrelated_condition(self):
        for text in ("for {}", "for {if done {break}}", "for time.Since(t)<0*time.Second {}"):
            self.assertFalse(self.probe(text))
