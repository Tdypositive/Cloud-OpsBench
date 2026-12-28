"""Structured context parity and byte savings on the same evidence state."""
import json
import re
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from cdea_prompt_context import render_cdea_context,GUIDANCE
from native_cdea_acquisition import NativeCDEA
from test_cdea_diagnostic_goals import DiagnosticGoalsTests,PlacementQuestionTests
from test_asrs_code_defect import add
from evidence_ledger import EvidenceLedger

HEADINGS={"CDEA observed signal comparison inputs","CDEA evidence receipt index",
          "CDEA scoped cross-channel inputs","CDEA mechanism-oriented evidence use",
          "CDEA local mechanism evidence comparison","CDEA unresolved diagnostic questions"}


def structured_sections(text):
    """For offline parity tests only, parse the exact derived JSON views."""
    chunks=re.split(r"\n\n## ([^\n]+)\n",text)
    out={}
    for name,body in zip(chunks[1::2],chunks[2::2]):
        if name not in HEADINGS:
            continue
        first=min((body.find(ch) for ch in ("[","{") if ch in body),default=-1)
        if first<0:
            if name!="CDEA mechanism-oriented evidence use":
                raise ValueError("Missing derived data: "+name)
            continue
        value,end=json.JSONDecoder().raw_decode(body[first:])
        if body[first+end:].strip():
            raise ValueError("Unexpected content after derived JSON: "+name)
        if name in out:
            raise ValueError("Duplicate section")
        out[name]=value
    return out


class PromptContextTests(unittest.TestCase):
    def render(self,ledger,registry,records=()):
        acq=NativeCDEA(ledger,SimpleNamespace(remaining=200),registry,None,{})
        acq.records=list(records)
        with patch.object(acq,"_evaluated_local",return_value=[]):
            original=render_cdea_context(ledger,acq,compact=False)
            compact=render_cdea_context(ledger,acq)
        self.assertEqual(structured_sections(original),structured_sections(compact))
        self.assertLessEqual(len(compact.encode()),len(original.encode()))
        return original,compact

    def test_empty_and_sparse_states_do_not_expand(self):
        self.assertEqual(self.render(EvidenceLedger("boutique"),{}),("",""))
        ledger=EvidenceLedger("boutique")
        add(ledger,"GetAlerts",{},"No anomalies")
        self.render(ledger,{})

    def test_source_inventory_incident_and_provenance_preserved(self):
        ledger=DiagnosticGoalsTests().incident()
        before=[dict(e) for e in ledger.entries]
        raw={e["step"]:ledger.raw(e["step"]) for e in ledger.entries}
        records=[{"read":{"status":"read","receipt":ledger.entries[-1]},
                  "selected_basis":{"basis_refs":[5],"declared_tests":[],"declared_competition_test":False}}]
        original,compact=self.render(ledger,{},records)
        self.assertEqual(before,ledger.entries)
        self.assertEqual(raw,{e["step"]:ledger.raw(e["step"]) for e in ledger.entries})
        self.assertIn("CDEA evidence receipt index",structured_sections(compact))
        self.assertIn("CDEA unresolved diagnostic questions",structured_sections(compact))
        self.assertEqual(structured_sections(compact)["CDEA mechanism-oriented evidence use"][0]["basis_refs"],[5])
        self.assertLess(len(compact.encode()),len(original.encode()))

    def test_network_capability_and_failed_read_state_survive(self):
        fixture=PlacementQuestionTests()
        fixture.setUp()
        add(fixture.ledger,"GetResources",fixture.wide,fixture.wide_raw)
        add(fixture.ledger,"GetResources",fixture.labels,"unavailable",error="failed")
        old,new=self.render(fixture.ledger,fixture.registry)
        q=structured_sections(new)["CDEA unresolved diagnostic questions"][0]
        self.assertEqual(q["observability"]["placement_acquisition"],"no_current_novel_context_path")
        self.assertEqual(q["observability"]["direct_discriminators"],
            {"path_scoped_network_delay":"no_validated_acquisition_path",
             "path_scoped_packet_loss_rate":"no_validated_acquisition_path",
             "executed_request_path":"no_validated_acquisition_path"})
        if GUIDANCE in new:
            self.assertIn("not the environment",new)

    def test_all_guidance_variants_preserve_protocol_and_no_stop_decision(self):
        self.assertIn("original output protocol",GUIDANCE)
        self.assertIn("no acceptance or stopping decision",GUIDANCE)
        self.assertIn("do not refute",GUIDANCE)
        self.assertIn("not network RTT",GUIDANCE)
