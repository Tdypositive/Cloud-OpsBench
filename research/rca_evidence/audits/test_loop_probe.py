import unittest
from loop_probe import cues


class LoopProbeTest(unittest.TestCase):
    def test_quoted_and_comments(self):
        for path,txt in (("a.go",'// for time.Now() { read() }\nvar s = "read()"'),
                         ("a.py",'s = "while time(): read()"'),
                         ("a.js",'/* while (Date.now()) { readFile() } */')):
            self.assertEqual(cues({path:txt}),set())

    def test_clock_without_read(self):
        self.assertEqual(cues({"a.java":'while(System.nanoTime()<end){ x++; }'}),
                         {"loop","clock_header"})

    def test_read_inside(self):
        for path,txt in (("a.cs","for(int i=0;i<n;i++){ File.ReadAllBytes(p); }"),
                         ("a.go","for i:=0;i<n;i++ { os.ReadFile(path) }"),
                         ("a.js","for (const p of paths) { fs.readFileSync(p); }"),
                         ("a.py","for p in paths:\n    open(p).read()")):
            self.assertEqual(cues({path:txt}),{"loop","read_like_call"})

    def test_read_outside(self):
        self.assertEqual(cues({"a.go":"for i:=0;i<n;i++ { work() }; os.ReadFile(p)"}),{"loop"})

    def test_unknown(self):
        for files in ({},{"a.go":"for {"},{"a.py":"for :"},{"a.abc":"x"}):
            self.assertIsNone(cues(files))

    def test_large_header(self):
        self.assertEqual(cues({"a.py":"for _ in range(100_000): pass"}),{"loop","large_literal_header"})

    def test_optional_write(self):
        from loop_probe import scan
        text="for i:=0;i<n;i++ { w.Write(b) }"
        self.assertEqual(scan("a.go",text),{"loop"})
        self.assertIn("write_like_call",scan("a.go",text,include_writes=True))

    def test_unrelated_write(self):
        from loop_probe import scan
        text='for { log("w.Write(x)") }; w.Write(b)'
        self.assertNotIn("write_like_call",scan("a.go",text,include_writes=True))
