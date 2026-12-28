"""The list observation can satisfy an availability question only."""
import unittest

from asrs_workload import PORT, endpoint_inventory_context
from cdea_online_state import OnlineLedger
from test_cdea_manifest_route import fixture, TEMPLATE, acquisition, step


HEAD = "NAME ENDPOINTS AGE\n"
EMPTY = HEAD + "sample <none> 74s\npeer 10.0.0.4:443 2m\n"
OPEN = EMPTY.replace("<none>", "10.0.0.2:8080")
SERVICE = "Endpoints: 10.0.0.2\n"


def add(ledger, raw=EMPTY, **options):
    args = {"namespace": ledger.namespace, "resource_type":"ep"} | options
    ledger.append(step(len(ledger.entries)+1, "GetResources", args, raw))


class EndpointReuse(unittest.TestCase):
    def test_preserves_original_refs_and_separates_empty_from_missing(self):
        ledger = OnlineLedger("example")
        add(ledger)
        add(ledger, EMPTY.replace("74s", "80s"), resource_type="endpoints")
        result = endpoint_inventory_context(ledger, "sample", SERVICE)
        self.assertEqual(result, dict(state="inventory_context", inventory_refs=[1,2], displayed_value="empty"))
        self.assertIsNone(endpoint_inventory_context(ledger, "missing", SERVICE))
        self.assertEqual(ledger.raw(1), EMPTY)

    def test_declines_cross_scope_or_filtered(self):
        for args in (dict(namespace="outside"), dict(label_selector="app=sample"),
                     dict(show_labels=True), dict(name="peer"), dict(resource_type="svc")):
            ledger = OnlineLedger("example")
            add(ledger, **args)
            self.assertIsNone(endpoint_inventory_context(ledger, "sample", SERVICE))

    def test_declines_conflicting_and_incomplete_inputs(self):
        for raw in (OPEN, EMPTY+"sample <none> 77s\n", HEAD+"peer <none> 1m",
                    EMPTY.replace("74s", "?"), EMPTY+"truncated", "Error: no reply",
                    EMPTY.replace("<none>", "10.0.0.4:8080,..."), EMPTY.replace("<none>", "unknown")):
            ledger = OnlineLedger("example")
            add(ledger)
            add(ledger, raw)
            self.assertIsNone(endpoint_inventory_context(ledger, "sample", SERVICE))
        ledger = OnlineLedger("example")
        add(ledger, OPEN)
        self.assertIsNone(endpoint_inventory_context(ledger, "sample", "Endpoints: <none>"))
        self.assertIsNone(endpoint_inventory_context(ledger, "sample", "Endpoints: 10.0.0.8:80"))

    def test_reuse_drops_only_the_context_read(self):
        for raw, expected in ((EMPTY,"empty"), (OPEN,"populated")):
            e, calls, env = fixture(order="PS", GetAppYAML=TEMPLATE)
            add(e.ledger, raw)
            from test_cdea_manifest_route import NAMED
            e.ledger.append(step(4, "DescribeResource", dict(namespace="example", resource_type="services",
                                                            name="sample"), NAMED.replace("<none>", "10.0.0.2")))
            with env:
                acquisition(e)
            self.assertEqual(calls, ["deployments","GetAppYAML","pods","replicasets"])
            candidate, info = next((c,i) for c,i in e.ledger.evaluated if c.identity == PORT+"@app/sample")
            context = info["named_route_endpoint_capture"]
            self.assertEqual(context["displayed_value"], expected)
            self.assertEqual(context["inventory_refs"], [3])
            self.assertIsNone(context["endpoint_ref"])
            self.assertFalse(info["next_checks"])
            self.assertEqual(candidate.conditions["M"], "supported")
            self.assertEqual(candidate.conditions["L"], "unknown")
            self.assertEqual(candidate.conditions["X"], "unknown")
