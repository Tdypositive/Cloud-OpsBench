"""Native snapshot replay smoke tests: no labels, no model credentials."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"agents"/"cloudops_agent"))
from tools.snapshot import KubernetesTools
from adapter import SnapshotAdapter
from predicates import resource_rows

class NativeReplayTests(unittest.TestCase):
    def test_native_cache_hit_vs_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            cache={
                'CheckServiceConnectivity:{"namespace":"boutique","service_name":"frontend","port":80}':"Connection failed",
                'GetResources:{"resource_type":"pods","name":"","namespace":"boutique"}':"NAME  READY\nfrontend-test  1/1"
            }
            (root/"tool_cache.json").write_text(json.dumps(cache))
            s=KubernetesTools(str(root),system="boutique")
            a=SnapshotAdapter(s,"fixture")
            for port,status in ((80,"recorded"),(81,"unavailable")):
                r=a.execute("CheckServiceConnectivity",{"namespace":"boutique","service_name":"frontend","port":port})
                self.assertEqual(r.status,status)
            good=a.execute("GetResources",{"resource_type":"pods","namespace":"boutique"})
            self.assertEqual(good.status,"recorded")
            self.assertEqual(resource_rows(good.text)[0]["values"]["NAME"],"frontend-test")
            missing=a.execute("GetResources",{"resource_type":"pods","namespace":"boutique","name":"unknown"})
            self.assertEqual(missing.status,"unavailable")
    def test_real_boutique_snapshot_inventory(self):
        case=ROOT/"benchmark"/"boutique"/"admission"/"1"
        # Only query actual operational data; never read metadata or labels.
        s=KubernetesTools(str(case),system="boutique")
        a=SnapshotAdapter(s,"development-smoke")
        r=a.execute("GetResources",{"resource_type":"pods","namespace":"boutique","show_labels":True})
        self.assertEqual(r.status,"recorded")
        rows=resource_rows(r.text)
        self.assertGreater(len(rows),0)
        self.assertTrue(any("LABELS" in row["values"] for row in rows))
        unknown=a.execute("GetResources",{"resource_type":"pods","namespace":"boutique","name":"__never_observed__"})
        self.assertEqual(unknown.status,"unavailable")

if __name__=="__main__":
    unittest.main()
