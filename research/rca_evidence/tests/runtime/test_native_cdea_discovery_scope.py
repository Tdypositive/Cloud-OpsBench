"""Only speculative aggregate discovery is deferred; explicit tests survive."""
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from cdea_workload_discovery import aggregate_only_discovery_targets
from advisor_plan import candidate_choices
from cdea_actions import Check


def row(**overrides):
    info={"validator":"snapshot_performance_context","native_condition_limits":{"M":"no_validated_native_path","L":"no_validated_native_path"},
          "mechanism_indication":{"status":"aggregate_mechanism_observed_not_candidate_verified"}}
    candidate=SimpleNamespace(identity="generic_cause@app/example",scope="snapshot",
                             conditions={"B":"supported","M":"unknown","L":"unknown","X":"unknown"})
    candidate.conditions.update(overrides)
    return candidate,info


class DiscoveryScope(unittest.TestCase):
    def test_defer_aggregate_without_native_paths_or_actionable_comparison(self):
        self.assertEqual(aggregate_only_discovery_targets([row()]),{"example"})
        self.assertEqual(aggregate_only_discovery_targets([row(B="unknown")]),{"example"})
        candidate,info=row(B="unknown")
        info["mechanism_indication"]["latency_increases"]=[{"quantile":"p99"}]
        self.assertFalse(aggregate_only_discovery_targets([(candidate,info)]))
        for change in ({"M":"supported"},{"X":"conflict"},{"L":"refuted"}):
            self.assertFalse(aggregate_only_discovery_targets([row(**change)]))
        candidate,info=row()
        del info["native_condition_limits"]["M"]
        self.assertFalse(aggregate_only_discovery_targets([(candidate,info)]))

    def test_same_native_pool_preserves_explicit_test_and_other_discovery(self):
        # The independent planner pool remains admitted; only workload
        # discovery receives the scope deferral, not certificate/local tests.
        candidate,info=row()
        info["next_checks"]=[{"tool":"GetAppYAML","arguments":{"app_name":"example"},"basis":1}]
        info["next_check_obligations"]=["M"]
        explicit=Check("validator_read","GetAppYAML",{"app_name":"example"})
        node=Check("component_discovery","CheckNodeServiceStatus",{"node_name":"worker","service_name":"kubelet"})
        service=Check("service_workload_discovery","DescribeResource",{"resource_type":"services","name":"other"})
        with patch("advisor_plan.admit_read_batch",return_value=({explicit.signature:(explicit,{1})},False)), \
             patch("cdea_component_discovery.component_discovery",return_value=[(node,{2})]), \
             patch("cdea_workload_discovery.workload_discovery",return_value=[(service,{3})]) as discovery:
            planned=candidate_choices([(candidate,info)],None,None,5,defer_aggregate_only_discovery=True)
            self.assertEqual({c.signature for c in planned[1]},{explicit.signature,node.signature,service.signature})
            discovery.assert_called_once_with(None,None,5,deferred_performance_targets={"example"})


if __name__=="__main__":
    unittest.main()
