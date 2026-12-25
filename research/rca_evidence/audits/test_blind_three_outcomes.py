"""Exercise all legal closed prefixes of the main batch using synthetic data."""
import unittest
from collections import Counter
from pathlib import Path
import os

from blind_three_main import COUNT, RESERVE, MODEL, inputs, reconcile, dump, digest
from blind_three_outcomes import analyze
from blind_three_arm import schedule
from branch_ledger import need


def exercise(slots):
    approval = dict(plan="simulation", calls=COUNT, reserve=RESERVE,
                    slots=[s[3] for s in slots], batch_cap=RESERVE+COUNT*250)
    def event(kind, **extra):
        return dict(kind=kind, plan="simulation", run="1", **extra)
    events = [event("claim", approval=approval)]
    raw = []
    judge = lambda c,p: p["id"].endswith("a")
    for n in range(COUNT+1):
        replies, account = reconcile(slots, approval, events, "1", raw)
        need(account["settled"] == n and account["held"] == 0 and account["debit"] == n*250,
             "Synthetic accounting mismatch")
        report = analyze(slots, replies, judge)
        seen = Counter(a for _, a, *_ in slots[:n])
        for arm in "ABC":
            values = report["primary"]["target_"+arm]
            need(values["missing"] == 22-seen[arm] and values["abstain"] == seen[arm],
                 "Missing reply treated as abstention")
        for v in report["differences"].values():
            need(v["planned"] == 22 and v["lower"] <= v["primary"] <= v["upper"],
                 "Lost denominator or invalid bounds")
        if n == COUNT:
            break
        _, arm, key, pid = slots[n]
        events.append(event("reserve", request=pid, slot=pid, index=n))
        _, held = reconcile(slots, approval, events, "1", raw)
        need(held["held"] == RESERVE and held["settled"] == n, "Open hold drift")
        rid = "simulated-" + str(n)
        events.append(event("settle", request=pid, receipt=digest([MODEL, rid]), debit=250, index=n))
        answer = (dict(choice=None, evidence_ids=[]) if arm in "AB" else
                  dict(choice=None, event=None, joint=None, target_direction=None))
        usage = dict(prompt_tokens=100, completion_tokens=100, total_tokens=200,
                     completion_tokens_details=dict(reasoning_tokens=50))
        raw.append(dict(id=rid, model=MODEL, usage=usage, choices=[dict(finish_reason="stop",
                   message=dict(content=dump(answer)))]))
    return dict(closed_prefixes=COUNT+1, open_holds=COUNT, provider_calls=0, labels_read=0)


class Outcomes(unittest.TestCase):
    def test_prefixes(self):
        from test_blind_three_main import mock_panel
        self.assertEqual(exercise(mock_panel())["closed_prefixes"], 67)

    def test_signs_and_strata(self):
        from test_blind_three_main import mock_panel
        from test_blind_event_coverage import raw
        from blind_event_coverage import event_body
        rows = [s[0] for s in mock_panel()[::3]]
        for row in rows:
            if row["case"][0] == 1:
                body = row["body"]
                prior = dict(body, observations=body["observations"][:-1])
                row["body"] = event_body(prior, "n.1", raw([]), "empty")[0]
        slots = schedule(rows)
        replies = []
        for row, arm, key, pid in slots:
            reply = dict(choice="a" if arm == "C" else "b")
            if arm == "C":
                reply.update(event=None, joint=None, target_direction=None)
            else:
                reply.update(evidence_ids=[])
            replies.append(dict(prompt_sha256=key,payload_sha256=pid,text=dump(reply)))
        result = analyze(slots, replies, lambda c,p: p["id"] == "a")
        self.assertEqual(result["sensitivity"]["C_minus_B"]["improved"], 15)
        self.assertEqual(result["differences"]["target_C_minus_B"]["primary"], 1)
        self.assertEqual(result["empty"]["target_C"]["right"], 2)
        self.assertEqual(result["ordered"]["target_C"]["right"], 20)


if __name__ == "__main__":
    slots, _, _ = inputs(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz")
    print("AUDIT66 simulation", dump(exercise(slots)))
