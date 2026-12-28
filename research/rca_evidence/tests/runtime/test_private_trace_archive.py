import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest

from private_trace_archive import collect, pack, ARM_FILES


class PrivateTraceArchiveTest(unittest.TestCase):
    def fixture(self, directory):
        root=Path(directory)/"runs"
        case="boutique/startup/1"
        arm="cdea_observable"
        base=root/case/arm
        base.mkdir(parents=True)
        (root/"plan.json").write_text(json.dumps({"arms":[arm],"assignments":[{"case":case,"arms":[arm]}]}))
        for name in ARM_FILES:
            (base/name).write_bytes(b"fixture bytes\n")
        (base/"credential.env").write_text("private not a replay file")
        return root,base

    def test_allowlist_missing_and_symlinks(self):
        with TemporaryDirectory() as directory:
            root,base=self.fixture(directory)
            files,manifest=collect(root)
            self.assertEqual(manifest["complete_arms"],1)
            self.assertFalse(any("credential.env" in name for name in files))
            (base/"observations.json").unlink()
            _,manifest=collect(root)
            self.assertEqual(manifest["complete_arms"],0)
            self.assertEqual(manifest["missing"][0]["missing"],["observations.json"])
            (base/"observations.json").symlink_to(base/"credential.env")
            with self.assertRaises(ValueError):
                collect(root)

    @unittest.skipUnless(shutil.which("gpg"),"GPG unavailable")
    def test_encrypted_archive_roundtrip_and_no_overwrite(self):
        with TemporaryDirectory() as directory:
            root,_=self.fixture(directory)
            output=Path(directory)/"trace.gpg"
            key="synthetic-test-passphrase-only"
            report=pack(root,output,key)
            self.assertTrue(report["encrypted"])
            self.assertFalse(report["uploaded"])
            self.assertEqual(report["complete_arms"],1)
            self.assertNotIn(b"fixture bytes",output.read_bytes())
            self.assertEqual(output.stat().st_mode & 0o777,0o600)
            home=Path(directory)/"decrypt"
            home.mkdir(mode=0o700)
            decoded=subprocess.run(["gpg","--homedir",str(home),"--batch","--no-tty",
                "--pinentry-mode","loopback","--passphrase-fd","0","--decrypt",str(output)],
                input=(key+"\n").encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True).stdout
            with tarfile.open(fileobj=io.BytesIO(decoded),mode="r:gz") as tar:
                manifest=json.load(tar.extractfile("archive-manifest.json"))
                for name,digest in manifest["sha256"].items():
                    self.assertEqual(hashlib.sha256(tar.extractfile(name).read()).hexdigest(),digest)
                self.assertEqual(set(tar.getnames()),set(manifest["sha256"])|{"archive-manifest.json"})
            with self.assertRaises(ValueError):
                pack(root,output,key)
            with self.assertRaises(ValueError):
                pack(root,Path(directory)/"other.gpg","short")


if __name__=="__main__":
    unittest.main()
