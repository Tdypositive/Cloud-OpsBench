"""Independent checks using archived per-trace controls. No agent or model import."""
from collections import Counter
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2] / "experiments" / "results"


def read(key):
    return json.loads((ROOT / (key + ".json")).read_bytes())


class NativeReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = read("NATIVE118")
        cls.rows = cls.result["rows"]

    def test_groups(self):
        rows = self.rows
        groups = self.result["by_family"]
        self.assertEqual(set(groups), {r["family"] for r in rows})
        slices = [(self.result["all"], rows), (self.result["wrong"], [r for r in rows if not r["draft"]])]
        slices.extend((total, [r for r in rows if r["family"] == key]) for key, total in groups.items())
        for total, samples in slices:
            self.assertEqual(len(samples), total["traces"])
            self.assertEqual(len({r["group"] for r in samples}), total["cases"])
            self.assertEqual(sum("missed" in r for r in samples), total["missed"])
            for k in ("native", "requests", "extra", "deliveries", "copies", "later_duplicate",
                      "proxy", "other_changes", "trimmed", "short", "same", "v3_changed", "direct_changed"):
                self.assertEqual(total[k], sum(r[k] for r in samples))
            for k in ("first_ab", "first_bc", "extra"):
                self.assertEqual(total[k if k != "extra" else "triggered"], sum(bool(r[k]) for r in samples))
            for k in ("shadow", "gates", "actions"):
                counts = Counter()
                for r in samples:
                    counts.update(r[k])
                self.assertEqual(dict(counts), total[k])

    def test_request_boundaries(self):
        refs = [x for x in read("STATE_GUIDANCE")["traces"] if x["exact"]]
        previous = {x["trace"]: x for x in read("FIXED107")["rows"]}
        recent = {x["trace"]: x for x in read("STATE_DELIVERY116")["rows"]}
        self.assertEqual(len(set(r["trace"] for r in self.rows)), 136)
        for r, ref in zip(self.rows, refs, strict=True):
            idx = r["trace"]
            direct = previous[idx]["direct"]
            self.assertEqual((idx, r["group"], r["draft"], r["short"]),
                             (ref["trace"], ref["group"], ref["correct"], ref["short"]))
            first = next((s["request"] for s in ref["rows"] if s["v3"] in ("offer", "reuse", "carry")), 0)
            self.assertEqual(r["first_ab"], first)
            self.assertEqual(r["v3_changed"], recent[idx]["v3"]["packet_requests"])
            self.assertEqual(r["parents"], direct["parents"])
            self.assertEqual(r["first_bc"], r["parents"][0]+1 if r["extra"] else 0)
            self.assertEqual(r["native"], sum(r["gates"].values()))
            self.assertEqual(sum(r["shadow"].values()), r["gates"].get("defer_to_v3", 0))
            self.assertEqual(r["extra"], len(r["actions"]))
            self.assertEqual(r["extra"], r["gates"].get("observed", 0))
            self.assertEqual(r["extra"], recent[idx]["direct"].get("extra_final", 0))
            self.assertEqual(r["copies"], sum(r["requests"]-i for i in r["parents"]))
            self.assertEqual(r["later_duplicate"], direct.get("later_native_duplicate", 0))
            self.assertEqual(r["proxy"], direct.get("proxy_tokens", 0))

    def test_shadow_never_issued_a_read(self):
        # Position-level results. A changed decision might change later opportunities.
        self.assertEqual(sum(r["same"] for r in self.rows), 19)
        for r in self.rows:
            self.assertEqual(r["same"], r["shadow"].get("selected", 0))
            if r["same"]:
                self.assertTrue(r["draft"])
                self.assertEqual(r["extra"], 0)
            if not r["draft"]:
                self.assertEqual(r["gates"].get("defer_to_v3", 0),
                                 r["shadow"].get("no_actionable_direct_gap", 0))
            for x in r.get("missed", {}).get("matched", []):
                self.assertEqual(x["gate"], "defer_to_v3")
                self.assertEqual(x["shadow"], {"reason": "no_actionable_direct_gap", "same": False})

    def test_previously_reachable_routes(self):
        prior = {r["trace"]: r for r in read("MISSED_EVIDENCE")["rows"]}
        forecasts = {(r["trace"], r["request"]): r for r in read("FORECAST103")["rows"]}
        identity = {(r["trace"], r["request"]): r for r in read("IDENTITY108")["rows"]}
        found = []
        for r in self.rows:
            i = r["trace"]
            self.assertEqual("missed" in r, bool(not r["draft"] and prior[i]["add_bm"] and not r["extra"]))
            if "missed" not in r:
                continue
            found.append(r)
            m = r["missed"]
            self.assertEqual(m["route"], [s["action"] for s in prior[i]["route"]])
            self.assertEqual(m["initial"], prior[i]["initial"])
            offer = next(x for x in m["matched"] if x["v3"] == "offer")
            self.assertEqual(offer["gate"], "defer_to_v3")
            key = (i, offer["parent"] + 1)
            self.assertEqual(m["route"][:2], [forecasts[key]["first"], forecasts[key]["second"]])
            self.assertTrue(identity[key]["verified"])
            self.assertFalse(forecasts[key]["joint"][1])
            self.assertTrue(forecasts[key]["joint"][-1])
        self.assertEqual((len(found), len({r["group"] for r in found})), (7, 6))
