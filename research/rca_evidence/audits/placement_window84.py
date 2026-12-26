"""Offline checks on placement timing. No scores, action ranking or decision hooks."""
import re

from cdea_node_probe import age_bounds
from observation_helpers import named


def pod_age(table, pod):
    """Only the exact pending Pod, with an unambiguous restart/age column."""
    if not isinstance(table,str) or not pod:
        return None
    rows = [line.split() for line in table.splitlines() if line.strip()]
    if not rows or rows[0][:5] != ["NAME", "READY", "STATUS", "RESTARTS", "AGE"]:
        return None
    matches = [r for r in rows[1:] if r[0] == pod]
    if len(matches) != 1 or len(matches[0]) < 5 or matches[0][2:4] != ["Pending", "0"]:
        return None
    return age_bounds(matches[0][4])


def created(raw, ns, rs, app, pod):
    """A controller report with a name, not a UID or authoritative creation timestamp."""
    if not isinstance(raw,str) or not all((ns,rs,app,pod)) or not named(raw,ns,rs):
        return None
    if any(len(re.findall(r"(?m)^"+k+r":", raw)) != 1 for k in ("Name","Namespace")):
        return None
    if re.findall(r"(?m)^Controlled By:[ \t]*(\S+)[ \t]*$", raw) != ["Deployment/"+app]:
        return None
    sections = re.split(r"(?m)^Events:[ \t]*", raw)
    if len(sections) != 2:
        return None
    rows = [line for line in sections[1].splitlines() if "SuccessfulCreate" in line
            and re.search(r"(?<![\w.-])"+re.escape(pod)+r"(?![\w.-])", line)]
    if len(rows) != 1:
        return None
    match = re.fullmatch(r"\s*Normal\s+SuccessfulCreate\s+(\S+)\s+replicaset-controller"
                         r"\s+Created pod: "+re.escape(pod)+r"\s*", rows[0])
    return age_bounds(match[1]) if match else None


def gap(first, second):
    if not valid(first) or not valid(second):
        return None
    return [first[0]-second[1], first[1]-second[0]]


def valid(interval):
    return (isinstance(interval, (list,tuple)) and len(interval) == 2
            and all(type(t) is int for t in interval) and interval[0] <= interval[1])


def closing_change(nodes, final, candidates, ready, attempt, changes, *, complete=False):
    """Synthetic only. Times increase on a verified common axis, uncertainty included.

    Each change adds exactly the nodes blocked only by that predicate. Shared
    blockers stay fixed. No other changes are permitted in the supplied history.
    A last loss is local to the displayed constraints, never an incident label.
    """
    def result(status, cause=None):
        return dict(status=status, last_loss=cause, incident_link="unknown")

    domain = set(nodes)
    pair = set(candidates)
    if (complete is not True or not domain or len(domain) != len(nodes)
            or len(pair) != 2 or len(candidates) != 2 or not pair <= final.keys()
            or not valid(ready) or not valid(attempt) or ready[1] >= attempt[0]):
        return result("unknown")
    blocked = {k:set(v) for k,v in final.items()}
    if set().union(*blocked.values()) != domain:
        return result("unknown")
    exclusive = {k:blocked[k]-set().union(*(v for j,v in blocked.items() if j != k)) for k in pair}
    if not all(exclusive.values()):
        return result("unknown")
    times = {}
    for key, affected, when in changes:
        if (key not in pair or key in times or not valid(when)
                or set(affected) != exclusive[key] or len(affected) != len(exclusive[key])):
            return result("conflict")
        times[key] = when
    for when in times.values():
        if when[0] > attempt[1]:
            return result("conflict")
    if set(times) != pair or any(w[1] >= attempt[0] for w in times.values()):
        return result("unknown")
    if max(v[1] for v in times.values()) < ready[0]:
        return result("blocked_at_entry")
    for key in pair:
        other, = pair-{key}
        if times[key][0] > max(ready[1], times[other][1]):
            return result("strict_last_loss", key)
    return result("unknown")
