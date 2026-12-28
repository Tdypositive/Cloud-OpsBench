import unittest
from types import SimpleNamespace
from diagnostic_effect import comparable_pairs,receipt_effect,attach_action_feedback


def finding(verdict="unknown",positive=(),negative=(),conflicts=()):
    return dict(verdict=verdict,positive=list(positive),negative=list(negative),source_conflicts=list(conflicts))


def question(m=None,scope=("local","obj")):
    return dict(scope=list(scope) if scope else None,conditions=dict(
        B=finding("supported",[1]), M=m or finding(), L=finding(),X=finding()))


def progress(changes=(),**kw):
    return dict(changes=list(changes),added=[],removed=[],relation_change=False,
                source_delta=[],changed_goals=[])|kw


class EffectTests(unittest.TestCase):
    def test_receipt_bound_not_reevaluation(self):
        q={"h":question(finding("supported",[2]))}
        p=progress([["h","M","unknown","supported"]])
        self.assertEqual(receipt_effect({"Q":{}},q,p,2,True,"observed")["outcome"],"receipt_bound_key_verdict")
        r=receipt_effect({"Q":{}},q,p,3,True,"observed")
        self.assertEqual(r["outcome"],"other_verdict_or_contrast_change")
        self.assertFalse(r["attributed"])

    def test_repeat_or_unavailable_never_progress_credit(self):
        q={"h":question(finding("supported",[2]))}
        p=progress([["h","M","unknown","supported"]])
        self.assertEqual(receipt_effect({},q,p,2,False,"observed")["outcome"],"repeat")
        self.assertEqual(receipt_effect({},q,p,2,False,"error")["outcome"],"unavailable")

    def test_conflict_and_loss_distinct_from_support(self):
        q={"h":question(finding("conflict",conflicts=[1,2]))}
        p=progress([["h","M","supported","conflict"]])
        self.assertEqual(receipt_effect({},q,p,2,True,"observed")["outcome"],"receipt_bound_conflict")
        p=progress([["h","M","supported",None]],removed=["h"])
        r=receipt_effect({}, {},p,2,True,"observed")
        self.assertEqual(r["outcome"],"other_verdict_or_contrast_change")
        self.assertEqual(r["lost"][0]["candidate"],"h")

    def test_same_bound_scope_local_contrast_not_exclusion(self):
        q={"a":question(finding("supported",[2])),"b":question(finding("refuted",negative=[3]))}
        pair=comparable_pairs(q)[0]
        self.assertEqual(pair["status"],"local_contrast")
        self.assertEqual(pair["contrasts"][0]["supported"],"a")
        before={"a":q["a"],"b":question()}
        p=progress([["b","M","unknown","refuted"]])
        r=receipt_effect({"Q":before},q,p,3,True,"observed")
        self.assertEqual(r["outcome"],"receipt_bound_local_contrast")
        self.assertEqual(r["new_local_contrasts"][0]["negative_refs"],[3])
        q["b"]["scope"]=["different"]
        self.assertFalse(comparable_pairs(q))

    def test_unknown_and_conflict_not_refutation(self):
        for m in (finding(),finding("conflict",conflicts=[2,3])):
            q={"a":question(finding("supported",[2])),"b":question(m)}
            self.assertEqual(comparable_pairs(q)[0]["status"],"no_verified_local_contrast")

    def test_information_only(self):
        r=receipt_effect({}, {},progress(source_delta=["demo"]),2,True,"observed")
        self.assertEqual(r["outcome"],"comparison_input_change")
        self.assertFalse(r["attributed"])

    def test_declared_type_match_not_resolution(self):
        effect=receipt_effect({},{"h":question(finding("supported",[2]))},
            progress([["h","M","unknown","supported"]]),2,True,"observed")
        ledger=SimpleNamespace(actions=[dict(ref=2,effect=effect)])
        record=dict(read=dict(receipt=dict(step=2)),selected_basis=dict(declared_tests=["M","L"]))
        attach_action_feedback(record,ledger)
        r=record["actual_diagnostic_effect"]
        self.assertEqual(r["declared_condition_type_matches"],["M"])
        self.assertEqual(r["declaration_scope"],"condition_type_only_not_candidate_resolution")

    def test_scoped_action_contract_counts_verified_axis_only(self):
        from cdea_actions import Check, CandidateReadCapability
        from cdea_mechanism_context import acquisition_basis

        def setup(*, scope=("local","obj"), batch=False, seen=True):
            check=Check("validator_read","DescribeResource",{"name":"demo"},evidence_refs=(1,))
            goal=frozenset({check.signature,"follow_up"} if batch else {check.signature})
            from dataclasses import replace
            check=replace(check,candidate_read_capabilities=(CandidateReadCapability(
                goal,goal,"h","M",("local","obj"),"direct_discriminator","predicate","test_validator",(1,)),))
            q=dict(question(finding("supported",[-1]),scope),validator="test_validator")
            effect=receipt_effect({},{"h":q},progress([["h","M","unknown","supported"]]),-1,True,"observed")
            receipt=dict(step=-1,tool=check.tool,args=check.arguments,status="observed")
            entries=[dict(step=1,status="observed"),receipt] if seen else [receipt,dict(step=1,status="observed")]
            ledger=SimpleNamespace(entries=entries,state={"Q":{"h":q}},actions=[dict(ref=-1,effect=effect)])
            return ledger, dict(read=dict(status="read",action=dict(tool=check.tool,arguments=check.arguments),
                                         receipt=receipt),selected_basis=acquisition_basis(check))

        for flags,expected in [
            ({}, "receipt_bound_declared_local_axis_change"),
            ({"scope":("foreign","obj")}, "usable_return_no_declared_local_axis_change"),
            ({"batch":True}, "usable_return_no_declared_local_axis_change"),
            ({"seen":False}, "basis_not_observed_before_action"),
        ]:
            with self.subTest(flags=flags):
                ledger,record=setup(**flags)
                attach_action_feedback(record,ledger)
                contract=record["observation_contract"]
                self.assertEqual(contract["outcome"],expected)
                self.assertFalse(contract["stop_rank_or_exclusion_authority"])
                self.assertEqual(bool(contract["scope_matches"]),not flags)
                self.assertEqual(contract["batch_or_successor_requires_re_admission"],flags.get("batch",False))
        ledger,record=setup()
        record["read"]["action"]["arguments"]={"name":"foreign"}
        attach_action_feedback(record,ledger)
        self.assertEqual(record["observation_contract"]["outcome"],"receipt_not_bound")
        ledger,record=setup()
        record["read"]["receipt"]["status"]="unknown"
        attach_action_feedback(record,ledger)
        self.assertEqual(record["observation_contract"]["outcome"],"return_unavailable")
