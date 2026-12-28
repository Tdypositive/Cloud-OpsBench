"""Reminder lifecycle, scope and input-integrity guards on synthetic observations."""
from copy import deepcopy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import cdea_integrated as v3
from remind99 import ARMS, MARK, Reminders, current
from test_evidence88 import REG, empty, append, TABLE, EMPTY


def add(acc,tool,raw,**args):
    ledger = acc.ledger
    append(ledger,tool,raw,**args)
    ledger.steps[-1].prompt = acc.shown
    acc.shown = v3.advance(acc,ledger.steps,address=True)
    return acc


def ready():
    ledger = empty()
    ledger.actions = []
    acc = NS(ledger=ledger,registry=REG,records=[],shown="")
    add(acc,"GetResources",TABLE,resource_type="pods",namespace="n")
    add(acc,"GetAlerts",EMPTY)
    assert acc.records[-1]["reason"]=="offer"
    return acc


def miss(raw="No matching resources"):
    return add(ready(),"GetRecentLogs",raw,service_name="client",namespace="n")


class Renewal(unittest.TestCase):
    def test_unchanged_and_unknown(self):
        acc = miss("other observation")
        self.assertEqual(current(acc,acc.ledger.steps)[0],("broad",))
        acc = miss()
        self.assertEqual(current(acc,acc.ledger.steps)[0],("unobserved","broad"))
        acc = miss("Error: tool unavailable")
        self.assertEqual(current(acc,acc.ledger.steps)[0],ARMS)

    def test_once_without_mutation(self):
        acc = miss()
        tracker = Reminders()
        saved = deepcopy(acc.records)
        text = tracker.update(acc,acc.ledger.steps,"unobserved")
        self.assertIn(MARK,text)
        self.assertNotIn("root_cause",text)
        self.assertEqual(saved,acc.records)
        add(acc,"GetRecentLogs","No recent logs",namespace="n",service_name="other")
        self.assertFalse(tracker.update(acc,acc.ledger.steps,"unobserved"))
        self.assertEqual(len(tracker.events["unobserved"]),1)

    def test_unseen_or_changed_source(self):
        for attr,value in [("prompt",""),("observation","changed")]:
            acc = miss()
            setattr(acc.ledger.steps[-1 if attr=="prompt" else 0],attr,value)
            self.assertIsNone(current(acc,acc.ledger.steps))

    def test_do_not_retry_even_if_read_failed(self):
        acc = add(ready(),"GetResources","Error: missing",resource_type="deployment",namespace="n")
        row = acc.records[1]["packet"]
        with patch("remind99.decide",return_value=([row],"offer")):
            self.assertIsNone(current(acc,acc.ledger.steps))

    def test_conflict_changed_question_or_arguments(self):
        for reason in ["conflict","unresolved_tie","no_admissible_check","reuse"]:
            acc = miss()
            with patch("remind99.decide",return_value=([acc.records[1]["packet"]],reason)):
                self.assertIsNone(current(acc,acc.ledger.steps))
        for field in ("namespace","resource_type","goals","refs"):
            acc = miss()
            changed = deepcopy(acc.records[1]["packet"])
            if field in ("namespace","resource_type"):
                changed["check"]["arguments"][field]="other"
            else:
                changed[field]=[3]
            with patch("remind99.decide",return_value=([changed],"offer")):
                self.assertIsNone(current(acc,acc.ledger.steps))

    def test_expiry_or_new_information(self):
        acc = miss()
        acc.records.insert(-1,dict(reason="conflict",packet=None))
        self.assertIsNone(current(acc,acc.ledger.steps))
        acc = ready()
        self.assertIsNone(current(acc,acc.ledger.steps))
        acc = miss()
        self.assertIsNone(current(acc,acc.ledger.steps+[NS(action_type="internal")]))

    def test_no_automatic_tool_or_state_changes(self):
        acc = miss()
        before = deepcopy(acc.ledger.entries)
        self.assertEqual(Reminders().update(acc,acc.ledger.steps,"error"),"")
        self.assertEqual(before,acc.ledger.entries)
