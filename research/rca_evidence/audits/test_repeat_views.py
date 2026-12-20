from repeated_source_views import AUTO_MARKER, OLD, encode, replay, restore, sha256, project, parse
import unittest


class Repeat(unittest.TestCase):
    def setUp(self):
        self.raw="package p\nfunc helper() {\n"+("\t// ordinary explanatory text\n\t\tf()\n"*50)+"}\n"
        self.row=dict(ref=-1,tool="GetSourceCode",arguments=dict(app_name="x",file_path="x.go"),
                      observation=self.raw)
        self.record=dict(self.row,step=-1,status="observed",error=None,
                         observation_sha256=sha256(self.raw.encode()).hexdigest())
        self.prompt=OLD+AUTO_MARKER+encode([self.row])

    def test_first_full_then_restore(self):
        for mode in ("layout","excerpt"):
            result=replay([self.prompt]*3,[self.record],mode)
            self.assertEqual(result["requests"],2)
            self.assertEqual(result["restored"],2)

    def test_loop_and_literal(self):
        raw=self.raw+'func wait(){\n for time.Since(start)<limit { }\n}\nvar s = `line\n\t// raw\nend`'
        for mode in ("layout","excerpt"):
            out=project(dict(self.row,observation=raw),mode)
            self.assertIn("for time.Since",out["observation"])
            self.assertIn("\n\t// raw",out["observation"])
            self.assertEqual(out["observation"].count("\n"),raw.count("\n"))

    def test_conflict(self):
        self.assertEqual(replay([self.prompt]*2,[self.record,dict(self.record,step=-2,
            observation_sha256="other")],"excerpt")["requests"],0)

    def test_incomplete(self):
        item=dict(self.row,observation=self.raw+"func invalid(")
        self.assertEqual(project(item,"excerpt"),item)

    def test_integrity(self):
        view=project(self.row,"excerpt")
        with self.assertRaises(AssertionError):
            restore(dict(view,observation="tampered"),{-1:self.record})

    def test_other_language(self):
        item=dict(self.row,arguments=dict(file_path="x.py"))
        self.assertEqual(project(item,"layout"),item)

    def test_directive_and_raw_text_preserved(self):
        text="//go:build linux\n\n"+self.raw+"var message = `begin\n\t// literal\nend`\n"
        out=project(dict(self.row,observation=text),"layout")
        self.assertIn("source_view",out)
        self.assertIn("//go:build linux",out["observation"])
        self.assertIn("\t// literal",out["observation"])

    def test_cue_span_preserved(self):
        text=self.raw+"func g(){\n for {\n if time.Since(start)>timeout {break}\n }\n}"
        for mode in ("layout","excerpt"):
            out=project(dict(self.row,observation=text),mode)
            self.assertIn("source_view",out)
            self.assertIn("time.Since(start)",out["observation"])
