"""Headers are schema, not evidence-item excerpts. Raw receipts remain intact."""
from copy import deepcopy
from hashlib import sha256
import unittest

from candidate_checkpoint import checkpoint
from evidence_span_handles import bind_handle, offer_spans


PODS = "NAME READY STATUS RESTARTS AGE"
HEADERS = (PODS, "NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE",
           "NAME READY UP-TO-DATE AVAILABLE AGE", "NAME DESIRED CURRENT READY AGE",
           "NAME STATUS ROLES AGE VERSION")


def receipt(ref, text, tool="GetResources", args=None, status="observed", error=None):
    return (dict(step=ref, status=status, error=error, tool=tool,
                 args={"resource_type": "pods", "namespace": "fixture"} if args is None else args,
                 observation_sha256=sha256(text.encode()).hexdigest()), text)


class TableHeaderSpanTest(unittest.TestCase):
    def test_all_plain_headers_contain_no_object_value(self):
        for header in HEADERS:
            for body in ("", "\na", "\na\nb"):
                with self.subTest(header=header, body=body):
                    v = {1: receipt(1, header + body)}
                    before = deepcopy(v)
                    self.assertEqual(offer_spans(v, []), {})
                    self.assertEqual(checkpoint(v, []), "")
                    self.assertEqual(v, before)

    def test_partial_excerpt_of_a_padded_header_is_still_schema(self):
        header = (" " * 25).join(PODS.split())
        self.assertGreater(len(header), 112)
        self.assertEqual(offer_spans({1: receipt(1, header + "\r\na")}, []), {})

    def test_real_data_line_preserved_with_original_offsets(self):
        row = "listed-workload-named-instance-1a2b3c 0/1 Failed 5 8m"
        text = PODS + "\n" + row
        v = {1: receipt(1, text)}
        spans = offer_spans(v, [])
        self.assertEqual(len(spans), 1)
        handle, span = next(iter(spans.items()))
        self.assertEqual(span["quote"], row)
        self.assertEqual(span["start"], len(PODS) + 1)
        self.assertEqual(bind_handle(handle, v, spans), span)
        self.assertIn(handle, checkpoint(v, []))

    def test_literal_in_logs_nonfirst_and_alternate_formats_still_bind(self):
        for tool, text, args in [
                ("GetRecentLogs", PODS, {"namespace": "fixture", "service_name": "worker"}),
                ("DescribeResource", PODS, {"namespace": "fixture", "name": "worker"}),
                ("GetSourceCode", PODS, {"app_name": "worker", "file_path": "main"}),
                ("GetResources", "x\n" + PODS, {}),
                ("GetResources", "NAME READY VALUE AGE", {}),
                *(("GetResources", PODS, {k: True})
                  for k in ("output_yaml", "output_wide", "show_labels"))]:
            with self.subTest(tool=tool, text=text, args=args):
                v = {1: receipt(1, text, tool=tool, args=args)}
                spans = offer_spans(v, [])
                self.assertEqual(len(spans), 1)
                key, record = next(iter(spans.items()))
                self.assertEqual(bind_handle(key, v, spans), record)

    def test_full_menu_does_not_fill_hole_with_older_unrelated_receipt(self):
        v = {i: receipt(i, "response " + str(i), "GetRecentLogs",
                        {"namespace": "fixture", "service_name": str(i)})
             for i in range(1, 7)}
        older = offer_spans(v, [])
        v[7] = receipt(7, PODS + "\na")
        spans = offer_spans(v, [])
        self.assertEqual(spans, {k: r for k, r in older.items() if r["ref"] > 1})
        self.assertEqual(len(spans), 5)

    def test_same_payload_does_not_leak_an_old_other_scope_or_failed_pointer(self):
        text = PODS + "\na"
        v = {1: receipt(1, text, "GetRecentLogs", {"namespace": "other", "service_name": "a"}),
             2: receipt(2, text)}
        self.assertEqual(offer_spans(v, []), {})
        self.assertEqual(offer_spans({3: receipt(3, "Failed lookup", status="failed", error=True)}, []), {})


if __name__ == "__main__":
    unittest.main()
