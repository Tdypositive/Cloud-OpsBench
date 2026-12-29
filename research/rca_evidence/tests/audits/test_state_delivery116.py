"""Cross-check the published projection audit against independent earlier records."""
import json
from pathlib import Path
import unittest


RESULTS = Path(__file__).resolve().parents[2] / "experiments" / "results"


def read(name):
    return json.loads((RESULTS / (name + ".json")).read_text(encoding="utf-8"))


class DeliveryAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = read("STATE_DELIVERY116")
        cls.rows = cls.report["rows"]

    def test_aggregate_from_rows(self):
        rows = self.rows
        self.assertEqual(len(rows), len({r["trace"] for r in rows}))
        for name, selected in (("all", rows), ("wrong", [r for r in rows if not r["draft"]]),
                               ("gained_wrong", [r for r in rows if not r["draft"] and r["gain"]])):
            actual = self.report["groups"][name]
            self.assertEqual((actual["n"], actual["cases"]),
                             (len(selected), len({r["group"] for r in selected})))
            for arm in ("v3", "summary", "direct"):
                totals = {}
                for row in selected:
                    for k, value in row[arm].items():
                        self.assertIs(type(value), int)
                        self.assertGreaterEqual(value, 0)
                        if value:
                            totals[k] = totals.get(k, 0) + value
                self.assertEqual(actual["arms"][arm], totals)

    def test_archived_inputs_and_gains(self):
        history = [r for r in read("STATE_GUIDANCE")["traces"] if r["exact"]]
        controls = {r["trace"]: r for r in read("FIXED107")["rows"]}
        self.assertEqual(set(controls), {r["trace"] for r in self.rows})
        for row, old in zip(self.rows, history, strict=True):
            control = controls[row["trace"]]
            self.assertEqual((row["trace"], row["group"], row["draft"]),
                             (old["trace"], old["group"], old["correct"]))
            blocks = [bool(x["chars"]) for x in old["rows"]]
            s = row["summary"]
            self.assertEqual((s["requests"], s["delta_requests"], s["delta_at_submit"]),
                             (len(blocks), sum(blocks), int(blocks[-1])))
            self.assertEqual(s["prior_delta_only"], int(any(blocks) and not blocks[-1]))
            d = row["direct"]
            self.assertEqual(row["draft"], control["draft_correct"])
            self.assertEqual((d["native"], d["extra"]), (control["native"], control["direct"]["extras"]))
            self.assertEqual((d["joint_competes"], int(row["gain"])),
                             (control["direct"]["mixed"], control["direct"]["gain"]))
            for arm in ("v3", "direct"):
                self.assertEqual(row[arm]["labelled_joint"], control[arm]["joint"])

    def test_receipt_and_projection_boundaries(self):
        for row in self.rows:
            for arm in ("v3", "summary", "direct"):
                a = row[arm]
                for key in ("native", "extra"):
                    for suffix in ("_next", "_final"):
                        self.assertEqual(a[key], a.get(key + suffix, 0))
                self.assertEqual(a.get("typed_entry", 0), a.get("copied_to_F", 0))
                self.assertEqual(a["labelled_joint"], a["labelled_visible"])
                self.assertLessEqual(a["labelled_final"], a["labelled_shown"])
                if arm != "summary":
                    self.assertEqual(a["delta_requests"], 0)
                if arm != "direct":
                    self.assertEqual(a["extra"], 0)
            self.assertEqual(row["v3"]["labelled_joint"], row["summary"]["labelled_joint"])
            if row["gain"] and not row["draft"]:
                d = row["direct"]
                self.assertEqual((d["labelled_extra"], d["joint_competes"]), (1, 1))
                self.assertEqual((d["labelled_link"], d["labelled_excluded"]), (0, 0))
