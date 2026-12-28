"""No-model checks of scope, non-fan-out and direction for displayed topology."""
import json
from types import SimpleNamespace as NS
import unittest

from pydantic import BaseModel
from cdea_static_contrast import completion,observed_comparison
from evidence_ledger import EvidenceLedger
from test_cdea_diagnostic_goals import signal
from test_asrs_code_defect import add
from test_incident_path_witness import tree


class DependencyArgs(BaseModel):
    service_name: str


class StaticComparison(unittest.TestCase):
    registry={"GetServiceDependencies":NS(args_schema=DependencyArgs)}

    def fixture(self,apps=("alpha","beta"),mismatched=False,other_window=False):
        ledger=EvidenceLedger("fixture")
        rows=[signal("Node","node-z",[
            "NETWORK_QUALITY_DEGRADED [TCP Retransmission] | Normal=1retrans -> Current=8retrans"])]
        for app in apps:
            quantile="p95" if mismatched and app=="beta" else "p50"
            row=signal("Service",app,[
                f"LATENCY_DEGRADATION [Slow Response] | {app}-{quantile}latency: Normal=1ms -> Current=9ms (+800%)"])
            if other_window and app=="beta":
                row["time_range"]="2025-12-24 00:00:00 ~ 2025-12-24 00:01:00"
            rows.append(row)
        add(ledger,"GetAlerts",{},json.dumps(dict(status="has_anomalies",alert_count=len(rows),alerts=rows)))
        return ledger

    def append(self,ledger,name,raw=None,*,ref=None):
        if ref is None:
            ref = len(ledger.entries)+1
        ledger.append(NS(step_id=ref,action_type="tool",action_name="GetServiceDependencies",
                         action_input={"service_name":name},error=None,
                         observation=raw if raw is not None else tree(name,"└── shared")))

    def test_same_scope_one_remaining_n_way_no_automatic_chain(self):
        x=self.fixture(("alpha","beta","gamma"))
        self.assertIsNone(completion(x,self.registry))
        self.append(x,"alpha")
        self.assertIsNone(completion(x,self.registry))
        self.append(x,"gamma")
        plan=completion(x,self.registry)
        self.assertEqual(plan[2],[1,2,3])
        check,=plan[1]
        self.assertEqual(check.arguments,{"service_name":"beta"})
        self.assertEqual(check.role,"semantic_comparison_input")
        self.assertFalse(check.condition_groups or check.competition_groups or check.decision_groups)
        self.assertIsNone(completion(x,{}))
        self.append(x,"beta",ref=-1)
        self.assertIsNone(completion(x,self.registry))
        update=observed_comparison(x,[{"ref":-1,"tool":"GetServiceDependencies"}])
        self.assertEqual(update["shared_displayed_descendants"],["shared"])
        self.assertEqual(len(update["displayed_trees"]),3)
        self.assertIsNone(observed_comparison(x,[]))

    def test_cross_scope_or_prior_failure_or_bad_tree_is_not_admitted(self):
        for kw in (dict(mismatched=True),dict(other_window=True)):
            x=self.fixture(**kw)
            self.append(x,"alpha")
            self.assertIsNone(completion(x,self.registry))
        for raw in ("unavailable",tree("alpha","├── shared"),tree("other","└── shared")):
            x=self.fixture()
            self.append(x,"alpha",raw)
            self.assertIsNone(completion(x,self.registry))
        x=self.fixture()
        self.append(x,"beta","unavailable")
        self.append(x,"alpha")
        self.assertIsNone(completion(x,self.registry))
        x=self.fixture()
        self.append(x,"alpha",ref=-1)
        self.assertIsNone(completion(x,self.registry))

    def test_unrelated_root_and_contradiction_suppress(self):
        x=self.fixture()
        self.append(x,"other")
        self.assertIsNone(completion(x,self.registry))
        self.append(x,"alpha")
        self.assertIsNotNone(completion(x,self.registry))
        self.append(x,"alpha",tree("alpha","└── different"))
        self.assertIsNone(completion(x,self.registry))
