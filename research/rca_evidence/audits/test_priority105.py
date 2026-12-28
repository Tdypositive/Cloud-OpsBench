from copy import deepcopy
from types import SimpleNamespace as NS
from unittest import TestCase

from cdea_priority import Target, compare, bind, PriorityAudit, direct_pool

S = ("scope", "unit")


def row(axis, name="a", status="actionable", **kw):
    return dict(candidate=name, axis=axis, scope=list(S), status=status,
                verdict="supported" if status == "resolved" else "unknown",
                refs=[1] if status in ("conflict", "resolved") else [], **kw)


def item(axis, priority=0, role="direct", rival="", name="a"):
    return dict(priority=[priority], targets=[Target(name, S, axis, role, rival)])


class Priorities(TestCase):
    def test_same_checks_different_state(self):
        pool = [item("M"), item("L", 1)]
        state = [row("M"), row("B", status="resolved"), row("L")]
        before = compare(pool, state)
        self.assertEqual((before["v3"], before["five"], before["dynamic"]), ([1],[0],[0]))
        state[0] = row("M", status="resolved")
        after = compare(pool, state)
        self.assertEqual(after["dynamic"], [1])
        self.assertEqual([s["level"] for s in after["scores"]], [5,1])

    def test_conflict_only_with_independent_check(self):
        state = [row("B","a","conflict"),row("M")]
        other = item("M", 1)
        self.assertEqual(compare([item("B"), other], state)["reason"], "incomplete_binding")
        result = compare([item("B",role="independent_conflict"), other],state)
        self.assertEqual(result["dynamic"], [0])
        self.assertEqual(result["scores"][0]["level"], 0)

    def test_material_competition_only(self):
        pool = [item("X",role="discriminator",rival="b"), item("B",1,name="z")]
        state = [row("X"), row("B","z")]+[row(a,"a","resolved") for a in "BML"]
        self.assertEqual(compare(pool, state)["reason"],"incomplete_binding")
        state.extend(row(a,"b","resolved") for a in "BM")
        result = compare(pool,state)
        self.assertEqual((result["five"],result["dynamic"]),([0],[1]))
        self.assertEqual(result["scores"][0]["level"],3)
        state.append(row("L","b","resolved"))
        self.assertEqual(compare(pool,state)["dynamic"], [0,1])
        self.assertEqual(compare([item("X"),pool[1]],state)["reason"],"incomplete_binding")

    def test_unchanged_original_when_scope_missing(self):
        pool = [item("B",1),item("M")]
        state = [row("B"),row("M") | dict(scope=["other"])]
        result = compare(pool,state)
        self.assertEqual(result["reason"],"incomplete_binding")
        self.assertEqual(result["dynamic"],result["v3"])
        self.assertEqual(result["five"],result["v3"])

    def test_dedup_ties_and_permutation(self):
        pool = [item("B"),item("M")]
        pool[0]["targets"] *= 3
        for name in ("renamed","different"):
            for order in (pool, pool[::-1]):
                data = deepcopy(order)
                for x in data:
                    x["targets"] = [Target(name,S,t.axis) for t in x["targets"]]
                state = [row("M",name),row("B",name)]
                trial = compare(data,state)
                for policy in ("v3","five","dynamic"):
                    self.assertEqual(trial[policy],[0,1])
                self.assertEqual(trial["scores"][0]["dynamic"][1],1)

    def test_strict_order_is_name_order_and_budget_independent(self):
        for name in ("alpha","omega"):
            for models in (0,1,100000):
                pool = [item("M",name=name),item("L",name=name)]
                state = [row("M",name,remaining=models),row("L",name,remaining=models)]
                for order in (pool,pool[::-1]):
                    chosen = compare(order,state)["dynamic"]
                    self.assertEqual([order[i]["targets"][0].axis for i in chosen],["M"])

    def test_no_inheritance_or_low_value_read(self):
        result = compare([item("L",1,"prerequisite"),item("B")],
                         [row("L",status="blocked"),row("B")])
        self.assertEqual(result["dynamic"],[1])
        self.assertEqual(result["scores"][0]["five"],[0,0,0,0,1])
        muted = compare([item("L"),item("B")],[row(k,status="resolved") for k in "LB"])
        self.assertEqual(muted["dynamic"],[])
        self.assertEqual(muted["five"],[])

    def test_wire_provenance_and_missing_impact(self):
        wire = dict(tool="Read",arguments={},basis=1)
        candidate = dict(check=wire,goals=["local_link"])
        view = [row("L",checks=[wire])]
        self.assertEqual(bind(candidate,S,view,[])[1],"direct")
        candidate["check"] = dict(wire,basis=2)
        self.assertFalse(bind(candidate,S,view,[])[0])
        candidate["goals"] = ["service_impact"]
        self.assertEqual(bind(candidate,S,view,[])[1],"impact_target_unverified")

    def test_no_policy_leak_into_v3_rows(self):
        history = NS(snapshot=lambda:[row("L",checks=[dict(basis=1)])])
        ledger = NS(entries=[{"step":1}], gap_history=history, evaluated=[])
        data = [dict(check=dict(basis=1),goals=["local_link"],priority=[1])]
        before = deepcopy(data)
        audit = PriorityAudit()
        audit.frame = dict(pool=[])
        audit.snapshot = history.snapshot()
        audit.capture(data, [(("Read","{}"),S)],ledger)
        self.assertEqual(data,before)
        self.assertEqual(audit.frame["reason"],"single")
        self.assertEqual(audit.frame["scores"][0]["level"],2)

    def test_separate_direct_pool_keeps_scopes_and_attempts(self):
        wire = dict(basis=1, key="x")
        other = dict(basis=2, key="y")
        view = [row("B",checks=[wire]),row("M",checks=[wire]),row("L",checks=[other])]
        def collect(prior=()):
            return direct_pool(view,lambda w:w["key"],prior)
        before = deepcopy(view)
        result = collect()
        self.assertEqual(len(result["rows"]),2)
        self.assertEqual(result["dynamic"],[0])
        self.assertEqual(len(result["rows"][0]["targets"]),2)
        self.assertEqual(len(collect({"x"})["rows"]),1)
        self.assertEqual(view,before)
        view.append(row("B","b",checks=[wire]) | dict(scope=["other"]))
        self.assertEqual(collect()["excluded_scopes"],1)
        self.assertEqual(collect()["rows"][0]["key"],"y")
