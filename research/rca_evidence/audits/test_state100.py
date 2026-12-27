"""State projection invariants over synthetic v3 evidence."""
from types import SimpleNamespace as NS
from inspect import signature
import unittest

import cdea_state_summary as m
import native_treatment
from test_remind99 import ready, add


def setup():
    a = ready()
    a.ledger.state.update(V={}, P=dict(kind="fresh", changes=[]))
    return a


def fmt(s):
    return str(s.step_id) + ":" + s.observation


def view(a, prompt=None):
    l = a.ledger
    if prompt is None:
        prompt = "\n".join(map(fmt, l.steps))
    return m.project(l, l.steps, a.records[-1], prompt, fmt)


def candidate(a, mechanism, verdict="supported", scope=("obj","now"), obj="app/z"):
    ident = mechanism+"@"+obj
    v = dict(B="supported", M=verdict, L="unknown", X="unknown")
    a.ledger.state["V"][ident] = v
    a.ledger.state["P"]["changes"].append([ident, "B", None, "supported"])
    proof = {k:dict(verdict=x, positive=[1,2] if x=="supported" else [],
                    negative=[2] if x=="refuted" else [], source_conflicts=[]) for k,x in v.items()}
    a.ledger.evaluated.append((NS(identity=ident), dict(candidate_source="observed",
                               competition_scope_key=scope, conditions=proof)))
    a.records[-1].update(packet=None,reason="no_admissible_check")
    return proof


class Projection(unittest.TestCase):
    def test_opt_in_only(self):
        self.assertIs(signature(native_treatment.execute).parameters["state_summary"].default, False)
        with self.assertRaises(ValueError):
            native_treatment.execute(None,None,None,cdea=True,asrs=False,settings=None,model=None,
                                     temperature=None,qwen=None,sdk=None,state_summary=True)

    def test_question_from_real_packet_without_second_action(self):
        a = setup()
        kind,data,refs = view(a)
        self.assertEqual((kind,refs,data["running_ready_rows_in_inventory"]),("gap",[1,2],1))
        self.assertNotIn("GetResources",m.render(kind,data,refs))

    def test_missing_or_truncated_receipt(self):
        a = setup()
        self.assertEqual(view(a,fmt(a.ledger.steps[0]))[0],"unverified_source")
        a.ledger.steps[0].observation += "changed"
        self.assertEqual(view(a)[0],"unverified_source")

    def test_same_name_other_namespace(self):
        a = setup()
        a.ledger.entries[0]["args"]["namespace"]="foreign"
        self.assertEqual(view(a)[0],"unverified_source")

    def test_new_identity_without_mechanism(self):
        a = setup()
        candidate(a,"not_confirmed","unknown")
        self.assertEqual(view(a)[0],"binding")
        self.assertNotIn("not_confirmed",m.render(*view(a)))

    def test_opposite_evidence_and_order(self):
        a = setup()
        candidate(a,"one")
        candidate(a,"two","refuted")
        text = m.render(*view(a))
        self.assertIn("refuted",text)
        self.assertIn("unknown",text)
        self.assertNotIn("rank_score",text)
        a.ledger.evaluated.reverse()
        self.assertEqual(text,m.render(*view(a)))

    def test_rename(self):
        a,b = setup(),setup()
        candidate(a,"one")
        candidate(b,"one",obj="app/renamed")
        self.assertEqual(m.render(*view(a)).replace("app/z","app/renamed"),m.render(*view(b)))

    def test_time_scope(self):
        a = setup()
        candidate(a,"one")
        candidate(a,"two",scope=("obj","earlier"))
        self.assertEqual(view(a)[0],"ambiguous_scope_or_proof")

    def test_contradictions_abstain(self):
        a = setup()
        proof = candidate(a,"one")
        proof["M"]["negative"]=[1]
        self.assertFalse(m.render(*view(a)))
        a.ledger.state["conflicts"]=[1]
        self.assertEqual(view(a)[0],"conflict")

    def test_unconfirmed_missing_and_failed(self):
        for raw,reason in (("[]","unknown"),("No matching resources","unknown"),
                           ("Error: tool unavailable","error")):
            a = add(setup(),"GetRecentLogs",raw)
            self.assertEqual(view(a)[0],reason)
            self.assertFalse(m.render(*view(a)))

    def test_closed_gap_and_repeat(self):
        a = setup()
        a.records[-1].update(packet=None,reason="no_admissible_check")
        self.assertEqual(view(a)[0],"no_update")
        candidate(a,"one")
        a.ledger.state["P"]["changes"]=[]
        self.assertFalse(m.render(*view(a)))
        a.ledger.state["P"]["kind"]="repeat"
        self.assertEqual(view(a)[0],"tie_or_repeat")

    def test_limits_keep_whole_contrast(self):
        a = setup()
        for n in range(10):
            candidate(a,str(n))
        self.assertEqual(len(view(a)[1]["local_tests"]),10)
        self.assertFalse(m.render(*view(a)))

    def test_counterfactual_not_rank(self):
        packet=dict(refs=[1,2],nodes=5,blocked=dict(first=2,second=4),
                    scope="instance",pod_step=1,minimal_relaxations=[["first"],["second"]])
        data,_=m.context(packet,None)
        self.assertEqual(data["passing_each_filter_in_isolation"],dict(first=3,second=1))
        self.assertNotIn("winner",data)
