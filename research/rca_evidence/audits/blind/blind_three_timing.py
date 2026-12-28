"""Descriptive Git accounting intervals and first-six missing-value bounds."""
from collections import Counter, defaultdict
import json
from statistics import median
import subprocess

from blind_node_review import dump
from blind_three_arm import score
from blind_three_partial import PID
from branch_ledger import SELECT, need, paths

HISTORY = [
    (66, "70dd3ecf50433a35e513f10f1e8393134368b506", "67ac8758a700a63d4e39452f99de05244136abf7", PID),
    (68, "2d83a28f7f35cf6e1f0298559c76f3348bd45f82", "9bfe145aab0ed3783985c4952037b1421e856269", "7bb5869dcfca5bca94370d36c813bae44c8ed7f347793d499a185034a1a038c6"),
]


def history(start, end, pid):
    """Require exactly one new event per commit on each marker-to-hold path."""
    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()
    def document(at):
        return json.loads(git("show", at+":"+paths(SELECT)+"journal.json"))
    base = document(start)
    path = git("rev-list", "--first-parent", "--reverse", start+".."+end).splitlines()
    prior = start
    for sha in path:
        need(git("rev-parse", sha+"^") == prior, "Unexpected ancestry")
        current = document(sha)
        event = current["events"][-1]
        base["events"].append(event)
        need(base == current and event["plan"] == pid, "Nonincremental history")
        yield event, int(git("show", "-s", "--format=%ct", sha))
        prior = sha


def elapsed(slots, events):
    claim, _ = events[0]
    need(claim["kind"] == "claim" and [s[3] for s in slots] == claim["approval"]["slots"],
         "Wrong schedule")
    intervals = []
    for j in range(1, len(events), 2):
        r, t = events[j]
        index = j//2
        arm, pid = slots[index][1], slots[index][3]
        need(r["index"] == index and r["request"] == pid and r["kind"] == "reserve", "Wrong reserve")
        if j+1 == len(events):
            intervals.append((arm, None))
            continue
        s, u = events[j+1]
        need(s["kind"] == "settle" and s["request"] == pid and s["index"] == index and u >= t,
             "Wrong settlement")
        intervals.append((arm, u-t))
    return intervals


def supplemental(slots, replies, judge):
    intervals = []
    for phase, start, end, pid in HISTORY:
        intervals.extend(elapsed(slots if phase == 66 else slots[13:], list(history(start, end, pid))))
    need(len(intervals) == 18 and [i+1 for i, (_, t) in enumerate(intervals) if t is None] == [13, 18],
         "Unexpected interruption boundary")
    observed = defaultdict(list)
    for arm, value in intervals:
        if value is not None:
            observed[arm].append(value)
    times = {a: dict(n=len(v), median=median(v), minimum=min(v), maximum=max(v)) for a,v in observed.items()}
    need(len(replies) == 16, "Missing receipt")
    touched = slots[:18]
    out = score(touched, replies, judge)
    cases = Counter(s[0]["case"] for s in slots if s[1] == "A")
    weights = [1/(len(cases)*cases[slots[i][0]["case"]]) for i in (12, 17)]
    print("AUDIT68 timing", dump(dict(seconds=times, holds=Counter(a for a,t in intervals if t is None),
                                      missing_weights=weights, attempted_cases=len({r["case"] for r, *_ in touched}),
                                      attempted_contrasts=out["contrasts"])))


if __name__ == "__main__":
    from blind_three_continuation import main
    main(supplement=supplemental)
