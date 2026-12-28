"""Synthetic placement scopes, actual CDEA continuation and execution boundary."""
import json
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from pydantic import BaseModel
from adaptive_intervention import run_ordinary_acquisition
from cdea_online_state import OnlineLedger
from cdea_placement_contrast import SECTION, comparisons
from cdea_prompt_context import render_cdea_context
from native_cdea_acquisition import NativeCDEA
from native_treatment import ChargedNativeTools

POD = """Name: sample-rs-p
Namespace: example
Labels: app=sample
Controlled By: ReplicaSet/sample-rs
Status: Pending
Node: <none>
Containers:
  server:
Node-Selectors: <none>
Tolerations: <none>
Events:
Warning FailedScheduling 10s default-scheduler 0/4 nodes are available: 1 node(s) were unschedulable, 3 node(s) didn't match Pod's node affinity/selector.
"""
RS = "Name: sample-rs\nNamespace: example\nControlled By: Deployment/sample\n"
DEP = "Name: sample\nNamespace: example\nNewReplicaSet: sample-rs (1/1 replicas created)\n"
YAML = """kind: Deployment
metadata:
  name: sample
  namespace: example
spec:
  template:
    spec:
      affinity:
        nodeAffinity:
          requiredDuringSchedulingIgnoredDuringExecution:
            nodeSelectorTerms:
            - matchExpressions:
              - key: pool
                operator: In
                values: [fast]
"""

class Describe(BaseModel):
    resource_type: str
    namespace: str
    name: str

class Manifest(BaseModel):
    app_name: str

def cluster(*,second_fast=False):
    return json.dumps(dict(node_count=4,nodes=[
        dict(name=f"fixture-{i}",status="Ready",
             labels={"pool":"fast" if (i==0 or second_fast and i==1) else "slow"},
             taints=["node.kubernetes.io/unschedulable:NoSchedule"] if i==0 else []) for i in range(4)]))

def step(ref,tool,args,raw,error=None):
    return NS(step_id=ref,action_type="tool",action_name=tool,action_input=args,observation=raw,error=error)

def symptom(name="pending_or_unschedulable_pod"):
    return NS(step_id=4,action_type="internal",action_name="SelectSymptom",action_input={"symptom_id":name},error=None)

def fixture(remaining=20,*,returned=DEP,second_fast=False):
    ledger=OnlineLedger("example")
    ledger.append(step(1,"DescribeResource",dict(resource_type="pods",namespace="example",name="sample-rs-p"),POD))
    ledger.append(step(2,"DescribeResource",dict(resource_type="replicasets",namespace="example",name="sample-rs"),RS))
    ledger.append(step(3,"GetAppYAML",dict(app_name="sample"),YAML))
    registry={"DescribeResource":NS(args_schema=Describe),"GetAppYAML":NS(args_schema=Manifest),
              "GetClusterConfiguration":NS(args_schema=None)}
    attempts=[]
    def execute(tool,args):
        attempts.append((tool,args))
        return dict(error=None,observation=cluster(second_fast=second_fast) if tool=="GetClusterConfiguration" else returned)
    def append(ledger,tool,args,raw,error):
        ledger.append(step(-len(ledger.entries),tool,args,raw,error))
    tools=ChargedNativeTools(NS(execute=execute),remaining)
    engine=NativeCDEA(ledger,tools,registry,None,{})
    engine.last_native_ref=3
    return engine,attempts,patch.dict(sys.modules,{"shared_gap_loop":NS(append_observation=append)})

def acquisition(eng, step=None, models=20):
    return run_ordinary_acquisition(eng,[step or symptom()],models,{"mode":"ordinary"})

def open_prerequisite(eng):
    record={}
    result=eng._dispatch(record,20,dict(tool="GetClusterConfiguration",arguments={}))
    assert result and result["status"]=="read"
    return record

def parsed(eng):
    text=eng.placement_comparison_context()
    return json.JSONDecoder().raw_decode(text.split(SECTION,1)[1])[0]


class PlacementContinuationTests(unittest.TestCase):
    def test_read_back_exact_scoped_prerequisite_through_ordinary_internal_path(self):
        eng,calls,mocks=fixture()
        with mocks:
            record=open_prerequisite(eng)
            offer=record["opened_placement_prerequisite"]
            self.assertEqual(offer["basis_refs"],[-3,1,2,3])
            self.assertEqual(offer["tool"],"DescribeResource")
            self.assertEqual(offer["arguments"]["name"],"sample")
            self.assertEqual(parsed(eng)["scoped_pending_input"],offer)
            self.assertEqual(parsed(eng)["comparisons"][0]["active_template_state"],"unknown_or_unbound")
            self.assertEqual(len(calls),1)
            out=acquisition(eng)
            self.assertIsNotNone(out)
            self.assertEqual(out["receipt"]["tool"],"DescribeResource")
            self.assertEqual(eng.records[-1]["trigger"],"scoped_placement_prerequisite_continuation")
            self.assertEqual(eng.records[-1]["continuation_after_step"],4)
            contract=eng.records[-1]["observation_contract"]
            self.assertEqual(contract["declaration"],"prerequisite_or_conditional_input")
            self.assertEqual(contract["receipt_ref"],out["receipt"]["step"])
            self.assertEqual(contract["basis_status"],"observed_before_action")
            self.assertEqual(contract["outcome"],"usable_input_not_declared_direct")
            self.assertTrue(contract["batch_or_successor_requires_re_admission"])
            self.assertFalse(contract["stop_rank_or_exclusion_authority"])
            self.assertFalse(contract["scope_matches"])
            data=parsed(eng)
            self.assertIsNone(data["scoped_pending_input"])
            contrast,=data["comparisons"]
            self.assertEqual(contrast["captured_nodes"],4)
            self.assertEqual(contrast["matches_active_template_and_cordoned"],1)
            self.assertEqual(contrast["not_blocked_by_displayed_predicates"],0)
            self.assertTrue(contrast["joint_cover_without_singleton"])
            diagnosis=contrast["incident_trigger_comparison"]
            self.assertEqual(diagnosis["snapshot_fit"],"only_joint_predicates_cover_snapshot")
            self.assertEqual(diagnosis["trigger_comparison"],"unresolved_between_displayed_mechanisms")
            self.assertEqual(diagnosis["unresolved_candidates"],
                             ["node_affinity_mismatch@app/sample","node_cordon_mismatch@app/sample"])
            self.assertEqual(diagnosis["candidates_ranked_by_incident_evidence"],[])
            self.assertEqual(contrast["singleton_covers_capture"],[])
            self.assertEqual({k:v["blocked_nodes"] for k,v in contrast["conditions"].items()},
                dict(cordon=1,effective_pod_selector=0,ordinary_taint=0,active_template_required_affinity=3))
            self.assertFalse(contrast["effective_pod_affinity_verified"])
            self.assertFalse(contrast["same_attempt_linkage_verified"])
            self.assertFalse(contrast["global_exclusion_verified"])
            # A registry name or the age printed in the FailedScheduling event
            # is not a validated source of same-attempt or historical state.
            eng.registry["GetHistory"]=NS(args_schema=None)
            prompt=render_cdea_context(eng.ledger,eng).split(SECTION,1)[1]
            self.assertNotIn("fixture-0",prompt)
            self.assertNotIn("GetHistory",prompt)
            temporal=json.JSONDecoder().raw_decode(prompt)[0]["comparisons"][0]["temporal_observability"]
            self.assertEqual(temporal["capability"],"no_validated_acquisition_path")
            self.assertEqual(set(temporal["unknown"]),
                             {"pre_incident_state","triggering_change","attempt_time_node_state",
                              "effective_pod_affinity","observed_recovery"})
            self.assertEqual(temporal["basis_refs"],[-4,-3,1,2,3])
            self.assertEqual(eng.ledger.state["V"]["node_affinity_mismatch@app/sample"],
                             dict(B="supported",M="supported",L="unknown",X="unknown"))
            self.assertIsNone(acquisition(eng))
            self.assertEqual(len(calls),2)

    def test_zero_remaining_dispatch_preserves_same_pending_intent_and_no_fake_evidence(self):
        enough,_,enough_mock=fixture()
        limited,calls,limited_mock=fixture(1)
        with enough_mock:
            expected=open_prerequisite(enough)
        with limited_mock:
            limited_record=open_prerequisite(limited)
            self.assertEqual(limited_record,expected)
            self.assertEqual(
                limited.placement_comparison_context(),enough.placement_comparison_context())
            self.assertIsNone(acquisition(limited))
            self.assertEqual(len(calls),1)
            self.assertEqual(len(limited.ledger.entries),4)
            stop=limited.records[-1]
            self.assertEqual(stop["status"],"execution_limit")
            self.assertIsNone(stop["read"])
            self.assertEqual(stop["execution_limit"]["action"]["arguments"]["name"],"sample")
            self.assertNotIn("actual_diagnostic_effect",stop)

    def test_unavailable_read_is_not_repeated_or_treated_as_refutation(self):
        eng,calls,mocks=fixture(returned="Error: deployment snapshot not available.")
        with mocks:
            open_prerequisite(eng)
            actual=acquisition(eng)
            self.assertNotEqual(actual["receipt"]["status"],"observed")
            self.assertIsNone(eng.current_placement_prerequisite())
            self.assertIsNone(acquisition(eng))
            self.assertEqual(len(calls),2)
            self.assertEqual(eng.ledger.state["V"]["node_affinity_mismatch@app/sample"]["M"],"unknown")

    def test_stale_conflicting_duplicate_and_incompatible_scope_never_dispatch(self):
        for mode in ("conflicting_cluster","native_read","unregistered","other_skill","another_source"):
            with self.subTest(mode=mode):
                eng,calls,mocks=fixture()
                with mocks:
                    open_prerequisite(eng)
                    if mode=="conflicting_cluster":
                        eng.ledger.append(step(5,"GetClusterConfiguration",{},cluster(second_fast=True)))
                    elif mode=="native_read":
                        eng.ledger.append(step(5,"DescribeResource",dict(resource_type="deployments",
                                            namespace="example",name="sample"),DEP))
                    elif mode=="unregistered":
                        del eng.registry["DescribeResource"]
                    elif mode=="another_source":
                        eng.ledger.append(step(5,"DescribeResource",dict(resource_type="replicasets",
                                            namespace="example",name="sample-rs"),
                                            RS.replace("Deployment/sample","Deployment/different")))
                    selected=symptom("external_http_failure") if mode=="other_skill" else symptom()
                    self.assertIsNone(acquisition(eng,selected))
                    self.assertEqual(len(calls),1)

    def test_equivalent_snapshot_ignores_unvalidated_opposite_histories(self):
        outcomes=[]
        for history in ("cordon predates affinity change","affinity predates cordon"):
            eng,_,mocks=fixture()
            with mocks:
                open_prerequisite(eng)
                self.assertIsNotNone(acquisition(eng))
                # Not a registered or independently validated source of history.
                eng.ledger.append(step(5,"GetHistory",{},history))
                view,=comparisons(eng.ledger,eng.ledger.evaluated)
                outcomes.append(view["incident_trigger_comparison"])
        self.assertEqual(outcomes[0],outcomes[1])
        self.assertEqual(outcomes[0]["trigger_comparison"],"unresolved_between_displayed_mechanisms")
        self.assertEqual(outcomes[0]["candidates_ranked_by_incident_evidence"],[])

    def test_one_unblocked_observed_node_is_not_hidden_by_event_counts(self):
        eng,calls,mocks=fixture(second_fast=True)
        with mocks:
            open_prerequisite(eng)
            self.assertIsNotNone(acquisition(eng))
            contrast,=comparisons(eng.ledger,eng.ledger.evaluated)
            self.assertEqual(contrast["covered_by_displayed_predicates"],3)
            self.assertEqual(contrast["not_blocked_by_displayed_predicates"],1)
            self.assertFalse(contrast["joint_cover_without_singleton"])
            self.assertEqual(contrast["incident_trigger_comparison"]["snapshot_fit"],
                             "captured_domain_partially_explained")
            self.assertFalse(contrast["same_attempt_linkage_verified"])


if __name__=="__main__":
    unittest.main()
