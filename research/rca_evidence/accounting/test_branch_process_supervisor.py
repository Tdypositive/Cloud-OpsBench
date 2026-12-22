"""Synthetic no-provider measurement contracts. No benchmark labels or stored experiment data."""
import contextlib,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import branch_process_supervisor as s
class Isolation(unittest.TestCase):
    def test_empty_private_directory_only(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);f=s.fresh(p);self.assertIsInstance(f,int);os.close(f)
            (p/"old.marker").touch();self.assertIsNone(s.fresh(p))
            (p/"old.marker").unlink();p.chmod(0o755);self.assertIsNone(s.fresh(p))
    def test_cannot_rebind_root(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"fresh";root.mkdir(mode=0o700);fd=s.fresh(root)
            root.rename(root.with_name("previous"));root.mkdir(mode=0o700)
            with patch.object(s,"_after",side_effect=AssertionError("unexpected read")) as after:
                self.assertEqual(s.after(fd,{},root),s.fallback());after.assert_not_called()
    def test_root_symlink_is_not_an_input(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"fresh";root.mkdir(mode=0o700);p=Path(d)/"link";p.symlink_to(root,target_is_directory=True)
            self.assertIsNone(s.fresh(p))
    def test_malformed_state_does_not_invoke_child(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);fd=s.fresh(p);folder=p/"native-arm-status";folder.mkdir()
            plan="a"*64;case="boutique/fiction/1";arms=("native_baseline","native_cdea")
            doc={"study":{"plan_id":plan,"model":"qwen3.8-flash","assignments":[{"case":case,"arms":arms}],"stateful_cdea":True,"arm_flags":{a:{"asrs":False} for a in arms}}}
            slot=s.hashlib.sha256((json.dumps([plan,case,arms[0]],separators=(",",":"))+"\n").encode()).hexdigest()
            (folder/(slot+".complete")).touch()
            with patch.object(s,"run_detached") as child:
                self.assertEqual(s.after(fd,doc,p),s.fallback());child.assert_not_called()
    def test_wrong_arm_artifact_links_never_read(self):
        for kind in ("file_symlink","hardlink","dir_symlink"):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as home:
                h=Path(home);p=h/"fresh";p.mkdir(mode=0o700);fd=s.fresh(p)
                m=p/"native-arm-status";m.mkdir()
                case="boutique/synthetic/0";arms=["native_baseline","native_cdea"];study="a"*64
                doc={"study":{"plan_id":study,"model":"qwen3.8-flash","assignments":[{"case":case,"arms":arms}],"stateful_cdea":True,"arm_flags":{a:{"asrs":False} for a in arms}}}
                slot=s.hashlib.sha256((json.dumps([study,case,arms[0]],separators=(",",":"))+"\n").encode()).hexdigest()
                for k in ("started","complete"):(m/(slot+"."+k)).touch()
                hidden=h/"other";hidden.mkdir();private=hidden/"canary";private.write_bytes(b"do-not-read")
                ap=p/case/arms[0];ap.parent.mkdir(parents=True)
                if kind=="dir_symlink":ap.symlink_to(hidden,target_is_directory=True)
                else:
                    ap.mkdir();dest=ap/"trace.json"
                    if kind=="file_symlink":dest.symlink_to(private)
                    else:os.link(private,dest)
                with patch.object(s,"run_detached") as invoke:
                    self.assertEqual(s.after(fd,doc,p),s.fallback());invoke.assert_not_called()
    def test_invalid_child_output_fields_no_leak(self):
        from forward_public import validate_public
        with self.assertRaises((ValueError,KeyError,TypeError,AssertionError)):
            validate_public({"copy_raw":"private sentinel"},["case"],{})
    def test_environment_or_nonempty_untrusted_spec_rejected(self):
        proc=subprocess.run([sys.executable,"-I","-B","-S",str(Path(s.__file__).with_name("branch_process_child.py"))],input=b"{}",env={"PRIVATE_TEST":"fictional"},capture_output=True)
        self.assertNotEqual(proc.returncode,0);self.assertEqual(proc.stdout,b"");self.assertEqual(proc.stderr,b"")
    def test_non_opt_in(self):
        self.assertFalse(s.eligible({"kind":"native","registration_provenance":{}}));self.assertFalse(s.eligible({"kind":"fixed","registration_provenance":{"prospective_observer":s.OPT}}))

