"""Passive per-request policies for fixture replay only. No tool executor or Submit access."""
import json

from cdea_gap_guidance import render
from cdea_integrated import decide, matches, usable_refs
from opportunities98 import canonical

MARK = "\n\n## Earlier optional check\n"
ARMS = ("error", "unobserved", "broad")


def eligible(status, reason):
    if reason == "no_new_receipt":
        if status == "error":
            return ARMS
        if status == "unknown":
            return ARMS[1:]
    if reason == "unchanged" and status == "observed":
        return ARMS[2:]
    return ()


def key(packet, reg, ns):
    w = packet["check"]
    return canonical(w["tool"], w["arguments"], reg, ns)


def current(acc, history):
    """Only renew a previously displayed action still winning for the same question."""
    ledger, reg = acc.ledger, acc.registry
    if not history or not acc.records or not ledger.entries or history[-1].action_type != "tool":
        return None
    entry, last = ledger.entries[-1], acc.records[-1]
    arms = eligible(entry["status"], last["reason"])
    if (not arms or last.get("packet") or entry["step"] != history[-1].step_id
            or last["request"] != entry["step"] + 1):
        return None
    # Current ledger includes even the failed attempt. Never restore an old answer.
    if last["reason"] == "unchanged":
        rows = last["frontier"]
    else:
        rows, reason = decide(ledger, reg, address=True)
        if reason != "offer":
            return None
    if not rows or not rows[0].get("check"):
        return None
    row = rows[0]
    action = key(row, reg, ledger.namespace)
    if not action or any(canonical(e["tool"], e["args"], reg, ledger.namespace) == action
                         for e in ledger.entries):
        return None
    prior = next((r for r in reversed(acc.records[:-1])
                  if r["reason"] in ("offer", "reuse", "unresolved_tie", "conflict",
                                     "no_admissible_check")), None)
    if not prior or prior["reason"] != "offer":
        return None
    old = prior["packet"]
    steps = {s.step_id:s for s in history}
    shown = steps.get(prior["request"])
    if (not shown or render(old) not in shown.prompt or key(old, reg, ledger.namespace) != action
            or old["goals"] != row["goals"] or old["check"] != row["check"]):
        return None
    refs = set(row["refs"])
    if (not refs or row["check"]["basis"] not in refs or refs != set(old["refs"])
            or not refs <= usable_refs(ledger) or max(refs) >= prior["request"]):
        return None
    for e in ledger.entries:
        if e["step"] in refs:
            s = steps.get(e["step"])
            if not s or s.action_type != "tool" or not matches(
                    e, s.action_name, s.action_input, s.observation, s.error):
                return None
    return arms, dict(action=action, refs=sorted(refs), request=last["request"],
                      offered=prior["request"], status=entry["status"], goals=row["goals"])


def notice(event):
    tool, args = event["action"]
    data = {"tool":tool, "arguments":json.loads(args), "refs":event["refs"]}
    return (MARK + "This earlier check remains open. Use it only if it would change "
            "your diagnosis.\n" + json.dumps(data, sort_keys=True, separators=(",",":")))


class Reminders:
    """Each policy records at most one reminder per canonical action in a single trace."""
    def __init__(self):
        self.events = {a:[] for a in ARMS}
        self.hits = {a:0 for a in ARMS}

    def update(self, acc, history, active=None):
        candidate = current(acc, history)
        if not candidate:
            return ""
        arms, event = candidate
        text = ""
        for arm in arms:
            self.hits[arm] += 1
            if any(e["action"] == event["action"] for e in self.events[arm]):
                continue
            self.events[arm].append(event)
            if arm == active:
                text = notice(event)
        return text
