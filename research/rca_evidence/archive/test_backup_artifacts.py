import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from backup_artifacts import backup_one, load_inventory, DEFAULT_INVENTORY

class BackupTests(unittest.TestCase):
    def setUp(self):
        self.data=b"synthetic archive bytes"
        self.row={"artifact_id":"123","name":"../../unsafe / name",
                  "github_zip_digest":"sha256:"+hashlib.sha256(self.data).hexdigest()}

    def test_verified_download_and_skip_existing(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)
            status,path=backup_one(dest,self.row,downloader=lambda p:p.write_bytes(self.data))
            self.assertEqual(status,"downloaded_verified")
            self.assertEqual(path.parent,dest)
            self.assertEqual(path.read_bytes(),self.data)
            def unexpected(p): raise AssertionError("Already verified archive must not be downloaded again")
            self.assertEqual(backup_one(dest,self.row,downloader=unexpected),("already_verified",path))

    def test_corrupt_download_not_saved(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)
            with self.assertRaises(ValueError):
                backup_one(dest,self.row,downloader=lambda p:p.write_bytes(b"bad"))
            self.assertEqual(list(dest.iterdir()),[])

    def test_never_replace_corrupt_existing(self):
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)
            _,path=backup_one(dest,self.row,downloader=lambda p:p.write_bytes(self.data))
            path.write_bytes(b"corrupt")
            with self.assertRaises(ValueError):
                backup_one(dest,self.row,downloader=lambda p:p.write_bytes(self.data))
            self.assertEqual(path.read_bytes(),b"corrupt")

    def test_real_inventory_snapshot(self):
        rows=load_inventory(DEFAULT_INVENTORY)
        self.assertEqual(len(rows),809)
        self.assertEqual(sum(int(r["size_in_bytes"]) for r in rows),297836963)
        self.assertEqual(len({r["artifact_id"] for r in rows}),809)
        self.assertTrue(all(r["backup_status"]=="not_verified" for r in rows))
        self.assertEqual(rows[0]["expires_at"],"2026-12-14T17:27:12Z")

if __name__=="__main__":
    unittest.main()
