"""Synthetic receipts for the same observer invoked by native_treatment."""
from types import SimpleNamespace as NS
from unittest import TestCase
import json

from pydantic import BaseModel
from cdea_lifecycle import OnlineGapHistory


class Args(BaseModel):
    name: str


REGISTRY = {"Inspect": NS(args_schema=Args)}


def wire(name=None):
    return dict(tool="Inspect", arguments={} if name is None else {"name": name},
                basis=1, supports="Failed operation", challenges="Normal operation")


def evidence(verdict="unknown", positive=(), negative=(), conflicts=()):
    return dict(verdict=verdict, positive=positive, negative=negative, source_conflicts=conflicts)


class Tracking(TestCase):
    def setUp(self):
        self.gaps = OnlineGapHistory()
        self.info = dict(candidate="hypothesis", competition_scope_key=["binding", "node"],
                         conditions={a: evidence() for a in "BMLX"}, candidate_source="observed",
                         next_check_obligations=["L"])
        self.ledger = NS(entries=[], steps=[], namespace="ns", evaluated=[(NS(identity="hypothesis"), self.info)])

    def observe(self, *, error=False, tool="List", args=None):
        step = len(self.ledger.entries) + 1
        self.ledger.entries.append(dict(step=step, status="error" if error else "observed",
                                        error=error, tool=tool, args=args or {}))
        self.ledger.steps.append(NS(action_input=args or {}, observation="found item"))
        self.gaps.observe(self.ledger, REGISTRY)

    def row(self, axis="L"):
        return next(r for r in self.gaps.snapshot() if r["axis"] == axis)

    def test_prerequisite_then_equivalent_proof_then_conflict(self):
        self.assertEqual(self.gaps.initial["status"], "open")
        self.observe()
        self.assertEqual(self.row("X")["kind"], "Coverage")
        self.info["next_checks"] = [wire()]
        self.observe()
        self.assertEqual(self.row()["requires"][0]["fields"], ["name"])
        self.info["next_checks"] = [wire("item")]
        self.observe()
        self.assertEqual(self.row()["checks"], [wire("item")])
        self.info["conditions"]["L"] = evidence("supported", [4])
        self.observe(tool="EquivalentRead")
        self.assertNotIn("checks", self.row())
        self.assertEqual(self.row()["refs"], [4])
        self.info["conditions"]["L"] = evidence("conflict", [4], [5])
        self.observe()
        self.assertEqual(self.row()["kind"], "Conflict")
        events = [r for f in self.gaps.frames for r in f["changes"] if r["axis"] == "L"]
        self.assertEqual([r["status"] for r in events],
                         ["open", "blocked", "actionable", "resolved", "conflict"])
        self.assertEqual([r["previous"] for r in events], [None]+[r["status"] for r in events[:-1]])

    def test_missing_scope_and_candidate_loss(self):
        self.observe()
        self.info["competition_scope_key"] = ["binding", "other"]
        self.observe()
        self.assertEqual(self.row()["scope"][-1], "other")
        self.assertEqual(sum(r["status"] == "untracked" for r in self.gaps.export()["current"]), 4)
        self.info["competition_scope_key"] = None
        self.observe()
        self.assertFalse(self.gaps.snapshot())
        self.assertEqual(len(self.gaps.frames[-1]["unbound"]), 1)
        self.assertEqual({r["status"] for r in self.gaps.export()["current"]}, {"untracked"})

    def test_failure_and_nonadoption(self):
        self.info["next_checks"] = [wire("item")]
        self.observe()
        before = self.gaps.snapshot()
        self.observe(tool="Other")
        self.assertEqual(before, self.gaps.snapshot())
        self.observe(error=True)
        self.assertEqual(before, self.gaps.snapshot())
        self.assertFalse(self.gaps.frames[-1]["changes"])
        self.assertEqual(self.gaps.frames[-1]["reason"], "no_usable_observation")

    def test_failed_check_no_longer_actionable_but_alternate_survives(self):
        self.info["next_checks"] = [wire("item"), wire("found")]
        self.observe()
        self.observe(error=True, tool="Inspect", args={"name": "item"})
        self.assertEqual(self.row()["checks"], [wire("found")])
        self.observe(error=True, tool="Inspect", args={"name": "found"})
        self.assertEqual(self.row()["status"], "open")
        self.assertEqual(self.row()["reason"], "attempt_without_evidence")
        self.assertNotIn("checks", self.row())

    def test_partial_or_stale_source_assessment_cannot_close(self):
        audit = dict(refs=[1], sources=["inventory"], sources_exhausted=True)
        self.info["gap_reviews"] = {"L": audit}
        self.observe()
        self.assertEqual(self.row()["status"], "open")
        audit.update(alternatives_exhausted=True, prerequisites_exhausted=True)
        self.observe()
        self.assertEqual(self.row()["status"], "unavailable")
        self.assertEqual(self.row()["verdict"], "unknown")
        self.info["next_checks"] = [wire("item")]
        self.observe()
        self.assertEqual(self.row()["status"], "actionable")
        self.info["gap_reviews"] = {}
        self.observe(tool="Inspect", args={"name":"item"})
        self.assertEqual(self.row()["status"], "open")

    def test_explicit_replacement_and_reappearance(self):
        review = dict(refs=[2], replacement="new", replacement_verified=True)
        self.info["gap_reviews"] = {"L": review}
        self.observe()
        self.assertEqual(self.row()["status"], "open")
        self.observe()
        self.assertEqual(self.gaps.frames[-1]["changes"][0]["status"], "superseded")
        saved, self.ledger.evaluated = self.ledger.evaluated, []
        self.observe()
        self.assertFalse(self.gaps.snapshot())
        self.assertTrue(any(r["status"]=="superseded" for r in self.gaps.export()["current"]))
        self.ledger.evaluated = saved
        self.info["gap_reviews"] = {}
        self.observe()
        self.assertEqual(self.row()["status"], "open")

    def test_refutation_and_bad_sources(self):
        self.observe(error=True)
        self.info["conditions"]["M"] = evidence("refuted", negative=[1])
        self.observe()
        self.assertEqual(self.row("M")["status"], "open")
        self.info["conditions"]["M"] = evidence("refuted", negative=[2])
        self.observe()
        self.assertEqual(self.row("M")["status"], "resolved")
        self.assertEqual(self.row("M")["verdict"], "refuted")

    def test_no_cross_run_or_mutable_selector_state(self):
        self.observe()
        self.gaps.snapshot()[0]["scope"].clear()
        self.assertTrue(self.row("B")["scope"])
        self.assertFalse(OnlineGapHistory().snapshot())
        json.dumps(self.gaps.export())
        with self.assertRaises(ValueError):
            self.gaps.observe(self.ledger, REGISTRY)

    def test_no_implicit_target_or_ungrounded_parameter(self):
        self.info["next_checks"] = [wire("not-seen")]
        self.observe()
        self.assertEqual(self.row()["status"], "open")
        self.info.update(next_checks=[wire("item")], read_goal_kind="context_only")
        self.observe()
        self.assertEqual(self.row()["status"], "open")
