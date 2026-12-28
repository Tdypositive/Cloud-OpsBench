import json
import unittest
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from asrs_code_defect import code_conditions
from code_semantic_review import prepare_packet,review_prompt as source_prompt
from semantic_response_normalization import normalize_code_response
from asrs_incident_bounded_review import acceptance_input,acceptance_qualified,review_prompt,QUALIFICATION
from semantic_shadow import semantic_shadow,bind_model,assess_incident
from semantic_experiment_guard import verify_incident_result
from test_incident_dependency_inputs import IncidentDependencyTests
from test_asrs_code_defect import add

class IncidentAcceptanceTests(unittest.TestCase):
    def setUp(self):
        fixture=IncidentDependencyTests()
        fixture.setUp()
        self.ledger=fixture.ledger
        add(self.ledger,"GetErrorLogs",{"namespace":"boutique","service_name":"demo"},"{}")
        add(self.ledger,"GetRecentLogs",{"namespace":"boutique","service_name":"demo"},"[]")
        add(self.ledger,"GetServiceDependencies",{"service_name":"entry"},
            "[Service]: entry (Entrypoint)\n[Upstream (Called By)]: none\n[Downstream (Calls)]:\nentry\n└── demo")
        add(self.ledger,"GetServiceDependencies",{"service_name":"demo"},
            "[Service]: demo\n[Upstream (Called By)]: entry\n[Downstream (Calls)]:\n(None - Leaf Service)")
        self.lead={"id":"H1","root_cause":"code_busy_loop","fault_object":"app/demo"}
        self.c,self.i=code_conditions(self.ledger,self.lead,observable=True)
        self.source_packet=prepare_packet(self.ledger,self.c,self.i,source_only=True)["packet"]
        self.source_response={"packet_id":self.source_packet["packet_id"],"verdict":"undetermined",
            "selected_cause":None,"effect_id":None,"effect_quote":None,"rationale":"Fixture mechanism.",
            "files":[{"ref":s["ref"],"status":"mechanism_indicated" if s["path"]=="main.go" else "no_specific_mechanism",
                "cause":"code_busy_loop" if s["path"]=="main.go" else None,
                "line_start":1 if s["path"]=="main.go" else None,"line_end":1 if s["path"]=="main.go" else None,
                "reason":"Fixture."} for s in self.source_packet["sources"]]}
        self.source=normalize_code_response(self.source_packet,self.source_response)|{"request_round":1}
        self.gate={"proposed":self.c.identity,"conditions":{self.c.identity:dict(self.c.conditions)},
            "decision":"abstain","terminal_status":"stalled","acceptance_policy":"observable_sufficient",
            "observable_competition":{"positive_or_unassessed_read_rivals":[],"pending_discriminative_reads":[]}}
        self.plan={"selected":None}
        self.reach={"state":"declared_native_path_limit","groups":[],"material_competition_pending":False}
        self.symptom="Service availability disruption"

    def prepare(self,gate=None,reach=None):
        return acceptance_input(self.ledger,self.c,self.i,gate or self.gate,self.plan,self.source,
            reach or self.reach,symptom=self.symptom)

    def response(self,p):
        return {"packet_id":p["packet_id"],"verdict":"incident_association_supported",
            "witness_ids":[1],"material_alternative_present":False,
            "rationale":"Synthetic positive comparison, not a real incident judgment."}

    def test_input_requires_exhaustion_and_no_conflict(self):
        p=self.prepare()["packet"]
        self.assertTrue(p["incident_path_witnesses"])
        self.assertEqual(p["conditions"]["L"],"unknown")
        self.assertIsNone(self.prepare(gate=self.gate|{"material_rivals":["other"]})["packet"])
        self.assertIsNone(self.prepare(reach=self.reach|{"state":"reachable"})["packet"])

    def test_last_request_executes_comparison_then_only_cached_result_can_be_reused(self):
        p=self.prepare()["packet"]
        response=self.response(p)
        with TemporaryDirectory() as tmp,semantic_shadow():
            state=SimpleNamespace(max_steps=1)
            model=SimpleNamespace(state=state,control=False,journal=Path(tmp)/"model.jsonl",records=[])
            def dispatch(prompt,key,tokens):
                row={"round":len(model.records)+1,"status":"received","finish_reason":"stop","text":json.dumps(response)}
                model.records.append(row)
                model.journal.write_text("\n".join(json.dumps(r) for r in model.records))
                return row
            model.request_semantic=dispatch
            bind_model(model)
            first=assess_incident(state,p,remaining_models=1,review_tokens=128,owner=model,review=model)
            self.assertTrue(acceptance_qualified(p,first))
            self.assertEqual(first["model_calls"],1)
            second=assess_incident(state,p,remaining_models=0,review_tokens=128,owner=model,review=model)
            self.assertEqual(second["model_calls"],0)
            self.assertTrue(second["reused"])
            self.assertEqual(len(model.records),1)

    def test_indexed_protocol_rejects_fabricated_duplicate_and_stale_ids(self):
        from asrs_incident_bounded_review import validate_response
        p=self.prepare()["packet"]
        self.assertEqual(p["schema"],"bounded_incident_review_v3")
        self.assertEqual(p["source_context"],self.source_packet)
        r=self.response(p)
        checked=validate_response(p,r)
        self.assertEqual(checked["selected_witnesses"],[p["incident_path_witnesses"][0]])
        for change in ({"witness_ids":[]},{"witness_ids":[99999]},{"witness_ids":[1,1]},
                       {"witness_ids":[True]},{"witness_ids":["1"]},{"packet_id":"stale"},
                       {"material_alternative_present":True},{"relation":"observed_dependency_path"}):
            self.assertIsNone(validate_response(p,r|change))
        self.assertFalse(validate_response(p,r|{"verdict":"undetermined","witness_ids":[]})["eligible_for_bounded_decision_study"])
        self.assertIsNone(validate_response(p,r|{"verdict":"undetermined"}))

    def test_indexed_catalogue_must_reconstruct_even_if_digest_matches(self):
        from asrs_incident_bounded_review import validate_response
        from performance_semantic_review import digest
        p=deepcopy(self.prepare()["packet"])
        p["incident_path_witnesses"][0]["path"]=["fabricated","demo"]
        p["packet_id"]=digest({k:v for k,v in p.items() if k!="packet_id"})
        self.assertIsNone(validate_response(p,self.response(p)))

    def test_source_context_is_required_and_bound_to_original_review(self):
        from asrs_incident_bounded_review import validate_response
        from performance_semantic_review import digest
        p=self.prepare()["packet"]
        self.assertEqual(p["source_context"],self.source_packet)
        self.assertEqual(p["source_context"]["packet_id"],self.source["packet_id"])
        for mode in ("missing","modified_line","rehashed_source","wrong_span"):
            q=deepcopy(p)
            if mode=="missing":
                q.pop("source_context")
            elif mode=="modified_line":
                q["source_context"]["sources"][0]["lines"][0][1]+=" changed"
            elif mode=="rehashed_source":
                s=q["source_context"]
                s["sources"][0]["lines"][0][1]+=" changed"
                s["packet_id"]=digest({k:v for k,v in s.items() if k!="packet_id"})
            else:
                q["source_indications"][0]["source_span"]="fabricated"
            q["packet_id"]=digest({k:v for k,v in q.items() if k!="packet_id"})
            self.assertIsNone(validate_response(q,self.response(q)),mode)
        self.assertIn("complete already observed",review_prompt(p))
        self.assertIn("Do not require unavailable direct execution proof",review_prompt(p))

    def test_merged_review_preserves_original_evidence_and_both_validations(self):
        from merged_incident_review import prepare,validate_response,review_prompt
        from asrs_incident_bounded_review import validate_response as validate_legacy
        p=prepare(self.ledger,self.c,self.i,self.gate,self.plan,self.reach,symptom=self.symptom)["packet"]
        old=self.prepare()["packet"]
        self.assertEqual(p["source_context"],old["source_context"])
        self.assertEqual(p["observations"],old["observations"])
        self.assertEqual(p["incident_path_witnesses"],old["incident_path_witnesses"])
        self.assertEqual(p["conditions"],old["conditions"])
        raw=self.response(old)
        raw.update(packet_id=p["packet_id"],source=self.source_response)
        checked=validate_response(p,raw)
        self.assertEqual(checked["incident_assessment"],validate_legacy(old,self.response(old)))
        self.assertTrue(checked["eligible_for_bounded_decision_study"])
        self.assertFalse(checked["native_acceptance_authorized"])
        self.assertIn("two semantic questions",review_prompt(p))
        self.assertEqual(self.c.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))
        for change in ({"witness_ids":[999]},{"witness_ids":[1,1]},{"material_alternative_present":True},
                       {"packet_id":"stale"},{"source":dict(self.source_response,files=[])}):
            self.assertIsNone(validate_response(p,raw|change))
        missing=deepcopy(raw)
        missing["source"]["files"][0].update(status="unknown",cause=None,line_start=None,line_end=None)
        self.assertIsNone(validate_response(p,missing))
        missing.update(verdict="undetermined",witness_ids=[])
        self.assertFalse(validate_response(p,missing)["eligible_for_bounded_decision_study"])
        for gate,reach,reads in ((self.gate|{"material_rivals":["other"]},self.reach,[]),
                                 (self.gate,self.reach|{"state":"reachable"},[]),
                                 (self.gate,self.reach,[{"status":"read"}])):
            self.assertIsNone(prepare(self.ledger,self.c,self.i,gate,self.plan,reach,
                symptom=self.symptom,strict_followups=reads)["packet"])

    def test_guard_reconstructs_both_review_packets(self):
        from asrs_incident_bounded_review import validate_response
        p=self.prepare()["packet"]
        response=self.response(p)
        incident=validate_response(p,response)|{"status":"structurally_valid_incident_assessment","request_round":2}
        event={"asrs_decision":self.gate|{"decision":"accept","terminal_status":"resolved_observable_incident",
                "reason":"observable_incident_assisted","eligible":[self.c.identity],"qualification":QUALIFICATION},
            "native_gate_before_semantic":self.gate,"lead_candidate":self.lead,"reviewed_candidate":self.lead,
            "decision":"accept","verification":QUALIFICATION,"strict_followups":[],"verdict":"supported",
            "evidence":[1],"review_attempts":[{"model_call":3}],
            "stop_transitions":[{"action":"review"},{"action":"accept"}],
            "performance_semantic_shadow":self.source,"bounded_incident_review":incident,
            "runtime_plan":self.plan,"native_gap_reachability":self.reach}
        with TemporaryDirectory() as tmp:
            path=Path(tmp)
            (path/"trace.json").write_text(json.dumps({"metadata":{"namespace":"boutique","query":self.symptom}}))
            rows=[{"step":e["step"],"tool":e["tool"],"arguments":e["args"],"observation":self.ledger.raw(e["step"]),
                "observation_sha256":e["observation_sha256"],"error":e["error"]} for e in self.ledger.entries]
            (path/"observations.json").write_text(json.dumps(rows))
            journal=[]
            for k,packet,prompt,raw in ((1,self.source_packet,source_prompt,self.source_response),(2,p,review_prompt,response)):
                journal.append({"round":k,"request_kind":"performance_semantic_shadow","packet_id":packet["packet_id"],
                    "status":"received","finish_reason":"stop","prompt_sha256":sha256(prompt(packet).encode()).hexdigest(),
                    "text":json.dumps(raw)})
            (path/"model.jsonl").write_text("\n".join(json.dumps(r) for r in journal))
            verify_incident_result(path,"assisted",event)
            invalid=deepcopy(event)
            invalid["bounded_incident_review"]["selected_witnesses"][0]["path"]=["fabricated"]
            with self.assertRaises(ValueError):
                verify_incident_result(path,"assisted",invalid)
            with self.assertRaises(ValueError):
                verify_incident_result(path,"shadow",event)
