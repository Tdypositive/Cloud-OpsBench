import json
import unittest
from unittest.mock import Mock
from evidence_ledger import EvidenceLedger
from test_asrs_code_defect import add, listing, manifest
from native_cdea_acquisition import NativeCDEA
from native_treatment import execute
from source_batch_pause import pause_reason


class PauseTest(unittest.TestCase):
    def setUp(self):
        self.l=EvidenceLedger("boutique")
        self.alert=dict(type="Service",name="demo",status="ABNORMAL",
            time_range="2026-01-01 01:00:00 ~ 2026-01-01 01:02:00",
            evidence=["RESOURCE_SATURATION [cpu_cfs] | Val=1s throttled",
                      "RESOURCE_SATURATION [cpu] | Normal=1 cores -> Current=2 cores (+100%)",
                      "LATENCY_DEGRADATION [Slow Response] | p99latency: Normal=1ms -> Current=3ms (+200%)"])
        self.source="package main\nfunc f(){ for time.Since(t)<timeout {} }"

    def load(self, bound=True):
        add(self.l,"GetAlerts",{},json.dumps(dict(status="has_anomalies",alert_count=1,alerts=[self.alert])))
        if bound:
            add(self.l,"GetAppYAML",dict(app_name="demo"),manifest())
        add(self.l,"ListCodeFiles",dict(app_name="demo"),listing())
        add(self.l,"GetSourceCode",dict(app_name="demo",file_path="main.go"),self.source)
        self.l.entries[-1]["step"]=self.l.steps[-1].step_id=-1
        return self.l.entries[-1]

    def test_pause_only_current_chain(self):
        latest=self.load()
        a=NativeCDEA(self.l,None,{},None,{})
        a.source_batch_pause="polling"
        read=dict(status="read",receipt=latest)
        a.records.append(dict(read=read,acquisition_scope="semantic_comparison_input_not_causal_proof"))
        a._acquire=Mock(return_value=None)
        self.assertEqual(a.complete_comparison_batch(read,None),0)
        a._acquire.assert_not_called()
        self.assertEqual(a.records[0]["source_batch_pause"]["remaining"],1)
        self.assertNotIn(-1,a.consumed_comparison_receipts)
        self.assertEqual(len(self.l.entries),4)

    def test_missing_effect(self):
        self.alert["evidence"].pop()
        self.assertIsNone(pause_reason(self.l,self.load(),"polling"))

    def test_unbound(self):
        self.assertIsNone(pause_reason(self.l,self.load(False),"polling"))

    def test_no_evidence_credit_for_ordinary_loop(self):
        self.source="func f(){for { work() }}"
        latest=self.load()
        self.assertIsNone(pause_reason(self.l,latest,"polling"))
        self.assertIsNotNone(pause_reason(self.l,latest,"one_file"))

    def test_foreign(self):
        self.alert["name"]="other"
        self.assertIsNone(pause_reason(self.l,self.load(),"polling"))

    def test_standalone_only(self):
        for cdea,asrs in ((True,True),(False,False),(False,True)):
            with self.assertRaises(ValueError):
                execute(None,None,None,cdea=cdea,asrs=asrs,settings={},model="",temperature=0,
                        qwen=False,sdk=None,stateful_cdea=True,source_batch_pause="polling")
