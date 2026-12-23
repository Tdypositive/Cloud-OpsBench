"""Use consistent, unfiltered Pod list presentations only to nominate one read.

No closure or object identity is established from names. The actual Pod,
ReplicaSet and active Deployment observations must pass their original gates.
"""
import ipaddress
import re

from asrs_scheduling import check
from asrs_workload import top_field
from observation_helpers import resource_type


_BASE = ("NAME", "READY", "STATUS", "RESTARTS", "AGE")
_WIDE = ("IP", "NODE")
_WIDE_EXTRA = ("NOMINATED", "NODE", "READINESS", "GATES")
_LABEL_KEY = r"(?:[A-Za-z0-9.-]+/)?[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9])?"
_LABEL_VAL = r"(?:[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9])?)?"
_DURATION = r"(?:[0-9]+(?:ns|us|ms|s|m|h|d|y))+"
_NAME = r"[a-z0-9](?:[-a-z0-9]*[a-z0-9])?(?:\.[a-z0-9](?:[-a-z0-9]*[a-z0-9])?)*"


def _common(raw, mode):
    lines = raw.splitlines()
    if not lines:
        return None
    head = tuple(lines[0].split())
    heads = {"base": (_BASE,), "labels": (_BASE + ("LABELS",),),
             "wide": (_BASE + _WIDE, _BASE + _WIDE + _WIDE_EXTRA)}
    if head not in heads[mode]:
        return None
    extra = 4 if head == _BASE + _WIDE + _WIDE_EXTRA else (2 if mode == "wide" else int(mode == "labels"))
    table = {}
    for line in lines[1:]:
        cols = line.split()
        if not cols:  # Native tables can end in a blank line; no new entry.
            continue
        core = cols[:-extra] if extra else cols
        if len(core) not in (5, 7):
            return None
        name, ready, status, restarts = core[:4]
        count = re.fullmatch(r"([0-9]{1,6})/([0-9]{1,6})", ready)
        if (not re.fullmatch(_NAME, name) or len(name) > 253 or name in table or not count
            or int(count[1]) > int(count[2]) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:_.-]*", status)
            or not re.fullmatch(r"[0-9]+", restarts) or not re.fullmatch(_DURATION, core[-1])):
            return None
        if len(core) == 7 and not (re.fullmatch(r"\("+_DURATION,core[4]) and core[5] == "ago)"):
            return None
        if mode == "labels":
            val = cols[-1]
            labels = val.split(",")
            if val != "<none>" and (not all(re.fullmatch(_LABEL_KEY + "=" + _LABEL_VAL, p) for p in labels)
                or len({p.partition("=")[0] for p in labels}) != len(labels)):
                return None
        elif mode == "wide":
            ip, node = cols[-extra:][:2]
            try:
                if ip not in ("<none>", "<pending>"):
                    ipaddress.ip_address(ip)
            except ValueError:
                return None
            if node not in ("<none>", "<pending>") and not re.fullmatch(_NAME, node):
                return None
            if extra == 4 and (cols[-2] not in ("<none>", "<pending>") and not re.fullmatch(_NAME, cols[-2])
                               or cols[-1] != "<none>" and not re.fullmatch(r"[0-9]+/[0-9]+",cols[-1])):
                return None
        table[name] = tuple(core[1:])
    return table or None


def congruent_pod_check(ledger, app):
    ns = ledger.namespace
    if not isinstance(app, str) or not re.fullmatch(_NAME, app):
        return None, ()
    dep, seen, tables, refs = [], {}, [], []
    for e, step in zip(ledger.entries, ledger.steps, strict=True):
        a, raw = e["args"], step.observation
        if a.get("namespace") != ns:
            continue
        kind = resource_type(a)
        if e["tool"] == "DescribeResource" and kind == "deployments" and a.get("name") == app:
            if (e["status"] != "observed" or e.get("error") or not isinstance(raw, str)
                or set(a) - {"namespace","resource_type","name"}):
                return None, ()
            dep.append((e["step"], raw))
        if e["tool"] != "GetResources" or kind != "pods":
            continue
        if (e["status"] != "observed" or e.get("error") or not isinstance(raw,str)
            or set(a) - {"namespace","resource_type","name","label_selector","show_labels","output_wide","output_yaml"}
            or any(type(a.get(k, False)) is not bool for k in ("show_labels","output_wide","output_yaml"))
            or a.get("name") is not None or a.get("label_selector") is not None
            or a.get("output_yaml") or a.get("show_labels") and a.get("output_wide")):
            return None, ()
        mode = "wide" if a.get("output_wide") else ("labels" if a.get("show_labels") else "base")
        if mode in seen and seen[mode] != raw:
            return None, ()
        table = _common(raw, mode)
        if table is None:
            return None, ()
        seen[mode] = raw
        tables.append(table)
        refs.append(e["step"])
    if (len(seen) < 2 or not dep or len({raw for _,raw in dep}) != 1
        or any(t != tables[0] for t in tables[1:])):
        return None, ()
    d = dep[0][1]
    if top_field(d,"Name") != app or top_field(d,"Namespace") != ns:
        return None, ()
    active = (top_field(d,"NewReplicaSet") or "").split()[:1]
    if not active or not re.fullmatch(_NAME, active[0]):
        return None, ()
    options = [p for p in tables[0] if p.startswith(active[0] + "-")]
    if len(options) != 1:
        return None, ()
    item = check("DescribeResource", {"resource_type":"pods","namespace":ns,"name":options[0]}, refs[0],
        "The exact observed Pod identifies the active workload and a relevant state.",
        "The Pod does not bind the active workload or relevant state.")
    return item, tuple(sorted(set(refs) | {r for r,_ in dep}))
