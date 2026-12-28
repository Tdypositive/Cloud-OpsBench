"""Candidate display must preserve identity, scope and exact provenance."""
import json
from copy import deepcopy
import unittest

from cdea_candidate_projection import prompt_view
from cdea_candidate_sets import bounded_view


def population(n):
    members = [dict(candidate="hypothesis_%02d@app/example" % i,
                    status="aggregate_context_only", basis_refs=[1, -1] if i%2 else [1])
               for i in range(n)]
    return dict(sets=[dict(kind="aggregate_context", scope=["window","w"],
                           members=members, ranking="none", coverage="unknown")],
                policy="example")


class CandidateProjectionTests(unittest.TestCase):
    def setUp(self):
        self.source = population(12)
        self.last = self.source["sets"][0]["members"][-1]

    def test_lossless_status_sharing(self):
        saved = deepcopy(self.source)
        group = prompt_view(self.source)["sets"][0]
        self.assertEqual(group["omitted_members"], 0)
        self.assertEqual(group["member_status"], "aggregate_context_only")
        actual = {row["candidate"]: row["refs"] for row in group["members"]}
        self.assertEqual(list(actual),[x["candidate"] for x in saved["sets"][0]["members"]])
        self.assertEqual(actual,{r["candidate"]:r["basis_refs"] for r in saved["sets"][0]["members"]})
        self.assertEqual(self.source,saved)
        self.assertEqual(group["ranking"], "none")

    def test_no_overflow(self):
        for n in (0,1,8):
            self.assertEqual(prompt_view(population(n)),bounded_view(population(n)))

    def test_no_increase(self):
        for n in range(9,60):
            size=lambda v:len(json.dumps(v,separators=(",",":")).encode())
            self.assertLessEqual(size(prompt_view(population(n))),size(bounded_view(population(n))))

    def test_preserve_fallback(self):
        self.assertEqual(prompt_view(population(100)),bounded_view(population(100)))

    def test_no_cross_window_join(self):
        p = self.source
        for w in ["w2","w3"]:
            p["sets"].append(dict(p["sets"][0], scope=["window",w]))
        v=prompt_view(p)
        self.assertEqual([x["scope"][1] for x in v["sets"]],["w","w2"])
        self.assertEqual(v["omitted_sets"],1)

    def test_nonaggregate(self):
        self.source["sets"][0]["kind"]="bound_local"
        self.assertEqual(prompt_view(self.source),bounded_view(self.source))

    def test_new_fields_not_dropped(self):
        self.last["extra"]="meaningful"
        self.assertEqual(prompt_view(self.source),bounded_view(self.source))

    def test_unverified_refs(self):
        for refs in ([],[True],[0],["1"]):
            self.last["basis_refs"]=refs
            self.assertEqual(prompt_view(self.source),bounded_view(self.source))

    def test_no_duplicate_identity(self):
        self.last["candidate"]=self.source["sets"][0]["members"][0]["candidate"]
        self.assertEqual(prompt_view(self.source),bounded_view(self.source))
