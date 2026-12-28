import json
from unittest import TestCase

from blind_design import blocked_requests, completion, line_view
from blind_node_review import INSTRUCTION, digest, dump, requests
from blind_review_scoring import MODEL, bind, summarize


class Design(TestCase):
    def test_case_rounds_and_controls(self):
        rows = [dict(case=("a", str(i)), status="a" if i else "b",
                     prompts=[str(i)+str(j)+arm for arm in "ABC"])
                for j in range(2) for i in range(4)]
        bank = blocked_requests(rows)
        self.assertEqual(dict(bank), dict(requests(rows)))
        self.assertEqual(bank, blocked_requests([dict(s,case=("other",s["case"][1]),
                                                   lead="hidden", target="ignored") for s in rows[::-1]]))
        keys = [k for k,_ in bank]
        self.assertEqual(completion(rows,keys[:6]),dict(blocks=2,cases=2,strata=2))
        self.assertEqual(completion(rows,keys[:12])["cases"],4)
        for i in range(12):
            self.assertEqual(completion(rows,keys[:i]+keys[i+1:12])["blocks"],3)

    def test_shared_answers(self):
        rows = [dict(case=("a",i), status="one", prompts=["a","a",str(i)]) for i in (1,2)]
        keys = [k for k,_ in blocked_requests(rows)]
        self.assertEqual(len(keys),3)
        self.assertEqual(completion(rows,keys)["blocks"],2)
        with self.assertRaises(ValueError):
            blocked_requests([dict(rows[0],prompts=["a"])])

    def prompt(self, question, text="Events:\r\n  α\n  β\n"):
        body = dict(question=question,candidates=[dict(id="h",fault_object="o",root_cause="r")],
                    observations=[dict(tool="DescribeResource",step=-4,status="observed",
                                       spans=[dict(id="E-4.7",text=text)])])
        return INSTRUCTION + dump(body)

    def reply(self, prompt, ref):
        return dict(prompt_sha256=digest(prompt), response_id=digest(prompt), model=MODEL,
                    status="received", finish_reason="stop", text=dump(dict(choice="h", evidence_ids=[ref])),
                    usage=dict(prompt_tokens=5,completion_tokens=3,total_tokens=8,
                               completion_tokens_details=dict(reasoning_tokens=0)))

    def test_lossless_lines_and_receipts(self):
        original = self.prompt("c")
        changed = line_view(original)
        body = json.loads(changed[len(INSTRUCTION):])
        spans = body["observations"][-1]["spans"]
        self.assertEqual([s["id"] for s in spans], ["E-4.7","E-4.16","E-4.20"])
        self.assertEqual("".join(s["text"] for s in spans), "Events:\r\n  α\n  β\n")
        rows = [dict(prompts=[self.prompt("a"),self.prompt("b"),changed])]
        key = digest(changed)
        bound, _ = bind(rows,[self.reply(changed,"E-4.20")])
        self.assertTrue(bound[key][2])
        bound, _ = bind(rows,[self.reply(changed,"E-4.19")])
        self.assertEqual(bound[key][0],"invalid")
        empty = self.prompt("empty","Events: <none>")
        self.assertEqual(line_view(empty), empty)
        with self.assertRaises(ValueError):
            line_view(original.replace("E-4.7","E-3.7"))

    def test_noop_and_incomplete_are_not_effect_pairs(self):
        a, b, c = map(self.prompt, "abc")
        rows = [dict(case=("k",1),lead={},prompts=[a,a,c]),
                dict(case=("k",2),lead={},prompts=[a,b,c])]
        result = summarize(rows,[self.reply(a,"E-4.7"), self.reply(b,"E-4.7")],
                           lambda case, choice:True)["results"]
        ab = result["original_to_expanded"]
        self.assertEqual((ab["matched"],ab["matched_changed"],ab["matched_cases"]), (2,1,1))
        self.assertEqual(ab["matched_case_delta"],0)
        self.assertIsNone(result["expanded_to_events"]["matched_case_delta"])
        self.assertIsNone(result["expanded_to_events"]["mean_case_delta"])


class Contrast(TestCase):
    def test_identity_blind_and_source_bound(self):
        from blind_contrast import project
        for name in ("abc","other"):
            items = [dict(root_cause=c, fault_object=name, id=k) for c,k in [("x","u"),("y","v")]]
            group = ["x@"+name,"y@"+name]
            body = dict(observations=[dict(step=1,status="observed")],candidates=items)
            view = dict(joint_cover_without_singleton=True, singleton_covers_capture=[],
                        displayed_relations=dict(basis_refs=[1], joint_covers=[group]))
            output = project(body,[view])
            self.assertEqual(output["joint_covers"],[["u","v"]])
            self.assertEqual(output,project(dict(body,candidates=items[::-1]),[view]))
            self.assertIsNone(project(dict(body,candidates=items[:1]),[view]))
            self.assertIsNone(project(dict(body,observations=[]),[view]))
            self.assertIsNone(project(body,[view,view]))
            self.assertIsNone(project(body,[dict(view,singleton_covers_capture=["x"])]))

    def test_same_scope_or_no_projection(self):
        from blind_contrast import contrast_pair
        body = dict(question="q",candidates=[],observations=[])
        a = INSTRUCTION+dump(body)
        b = INSTRUCTION+dump(dict(body,observations=[{}]))
        self.assertEqual(contrast_pair(a,b,None,None), (a,b,None))
        with self.assertRaises(ValueError):
            contrast_pair(a,INSTRUCTION+dump(dict(body,question="other",observations=[{}])),None,None)
