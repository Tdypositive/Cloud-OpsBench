"""Stage 126. Offline, one-sentence prompt diffs on the redacted 119 histories only."""
from collections import Counter
from dataclasses import dataclass, replace
import json
import re

import receipt123 as audit
from receipt123 import require
from shared_output_protocol import REMINDER, add_reminder
from snapshot import CLUSTER_SCOPED_RESOURCE_TYPES, normalize_resource_type


@dataclass(frozen=True)
class Event:
    ref: int
    tool: str
    args: dict
    text: str
    status: str


def name(value):
    return isinstance(value, str) and re.fullmatch(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?", value)


def scope(e):
    """Use only public fields. Silence on an ambiguous binding, filter or tool error."""
    if not e or e.status != "unknown" or type(e.ref) is not int or e.ref <= 0:
        return None
    a = e.args
    if not isinstance(a, dict) or not isinstance(e.text, str):
        return None
    ns = a.get("namespace")
    if e.tool == "GetResources":
        if (set(a) - {"resource_type", "namespace", "name", "output_wide", "show_labels"}
                or a.get("name") not in (None, "")
                or any(type(a.get(k, False)) is not bool for k in ("show_labels", "output_wide"))
                or (a.get("show_labels") and a.get("output_wide")) or not name(a.get("resource_type"))):
            return None
        kind = normalize_resource_type(a["resource_type"])
        if not kind:
            return None
        if kind in CLUSTER_SCOPED_RESOURCE_TYPES:
            if e.text == f"No {kind} found.":
                return "cluster", kind
        elif name(ns) and e.text == f"No resources found in {ns} namespace.":
            return "inventory", kind
        return None
    svc = a.get("service_name")
    if not name(ns) or not name(svc):
        return None
    if (e.tool == "GetErrorLogs" and set(a) == {"namespace", "service_name"}
            and e.text == f"No error logs found for {svc} in {ns} namespace."):
        return "logs", f"{ns}/{svc}"
    if (e.tool == "CheckServiceConnectivity" and set(a) == {"namespace", "service_name", "port"}
            and type(a["port"]) is int and 0 < a["port"] < 65536
            and e.text.casefold() == "connection failed"):
        return "tcp", f"{ns}/{svc}:{a['port']}"
    return None


def sentence(e, previous=None):
    item = scope(e)
    if item is None:
        return "", []
    family, obj = item
    who = f"Step {e.ref}"
    refs = [e.ref]
    if family == "inventory":
        ns = e.args["namespace"]
        before = scope(previous)
        if (before and before[0] == family and before[1] != obj
                and previous.ref + 1 == e.ref and previous.args["namespace"] == ns):
            who = f"Steps {previous.ref} and {e.ref}"
            obj = f"{before[1]} and {obj}"
            refs.insert(0, previous.ref)
        return (f"{who} returned empty results for {obj} in {ns}, which alone cannot establish "
                "absence because coverage is unverified."), refs
    if family == "cluster":
        return (f"{who} returned no cluster-wide {obj}, which alone cannot establish absence "
                "because coverage is unverified."), refs
    if family == "logs":
        return (f"{who} returned no error logs for {obj}, which alone cannot rule out "
                "errors during the incident."), refs
    return (f"{who} reports a failed connection check for {obj}, but this text alone cannot "
            "confirm a recorded probe failure or actual client traffic."), refs


def visible(body, event):
    """Validate a complete step block, not a substring shared by different calls."""
    if scope(event) is None:
        return False
    marker = f"\nStep {event.ref}\n"
    suffix = (f"\nAction: {event.tool}\nAction Input: {event.args}\n"
              f"Observation: {event.text}")
    if body.count(marker) != 1:
        return False
    part = re.split(r"\n\n(?:Step \d+\n|## Current Case\n)", body.split(marker)[1], maxsplit=1)
    return len(part) == 2 and part[0].endswith(suffix) and part[0].count("\nAction: ") == 1


def compose(prompt, event, prior, enabled=True):
    require(prompt.endswith(REMINDER) and prompt.count(REMINDER) == 1, "protocol boundary")
    body = prompt.removesuffix(REMINDER)
    require(add_reminder(body, True) == prompt, "unmodified prompt")
    note, refs = "", []
    if enabled and visible(body, event):
        note, refs = sentence(event, prior if visible(body, prior) else None)
    delta = "\n\n" + note if note else ""
    updated = add_reminder(body + delta, True)
    require(updated == body + delta + REMINDER and updated.count(REMINDER) == 1, "extra diff")
    require(not note or (note.count(".") == 1 and note.endswith(".") and "\n" not in note), "sentence")
    return updated, note, refs


def historical(rows, details):
    counts = Counter()
    changes = []
    totals = Counter()
    for row in rows:
        treated = row["arm"] == "native_cdea"
        online = {f["step"]: f["receipt"] for f in row.get("gap", [])}
        seen = {}
        for s in row["steps"]:
            # Decide before appending the current output and observation.
            n, p = s["step_id"], s["prompt"]
            event, prior = seen.get(n-1), seen.get(n-2)
            new, note, refs = compose(p, event, prior)
            require(compose(p, event, prior, False)[0] == p, "off switch")
            target = treated and online.get(n-1) == "unknown"
            require((p != new) == target == bool(note), "target/off-target")
            key = row["arm"] + ("/changed" if note else "/unchanged")
            counts[key] += 1
            if "## CDEA supplemental tool receipts" in p:
                require(p == new, "supplement drift")
                totals["supplement_prompts"] += 1
            if "## Open evidence checks" in p:
                require(p == new, "advice drift")
                totals["advice_prompts"] += 1
            if note:
                require(refs[-1] == n-1 and all(visible(p, seen[i]) for i in refs), "visibility")
                changes.append(dict(case=row["case"], repeat=row["round"], request=n,
                                    refs=refs, sentence=note, extra_chars=len(new)-len(p),
                                    next_action=s["action_name"], next_use=row["steps"][n-2]["use"]))
            if treated and s["action_type"] == "tool":
                seen[n] = Event(n, s["action_name"], s["action_input"], s["observation"], online[n])
    require(sum(counts.values()) == 161 and len(changes) == 4, "119 denominator")
    # Only now join hook-independent source checks and the original final scores.
    raw = [json.loads((audit.RESULTS / f"NATIVE119_{i}.json").read_bytes()) for i in (1, 2)]
    for x in changes:
        result, = [r for r in raw[x["repeat"]-1]["rows"] if r["case"] == x["case"]
                   and r["arm"] == "native_cdea"]
        entry, = [a for a in details if a["arm"] == "native_cdea" and a["case"] == x["case"]
                  and a["repeat"] == x["repeat"] and a["ref"] == x["request"]-1]
        x.update(historical_jra=result["metrics"]["JRA"], source=entry["source"])
    totals.update(extra_chars=sum(x["extra_chars"] for x in changes), off_exact=sum(counts.values()))
    return dict(counts=counts, checks=totals, changes=changes)


def example(tool, args, text, error=None):
    return Event(1, tool, args, text, audit.status(tool, args, text, error))


def block(e):
    return (f"\nStep {e.ref}\nThought: check\nAction: {e.tool}\n"
            f"Action Input: {e.args}\nObservation: {e.text}\n")


def single(event):
    # Render through the same boundary on a synthetic one-step history.
    prompt = block(event) + "\n## Current Case\n" + REMINDER
    updated, note, refs = compose(prompt, event, None)
    require((note, refs) == sentence(event), "single-step binding failure")
    require((updated != prompt) == bool(note), "diff")
    return note


def controls(rows):
    """Same paired population as stage 123. Score origin only after rendering both sides."""
    groups, by_case = Counter(), []
    for case in audit.cohort(rows):
        api = audit.KubernetesTools(str(audit.ROOT / "benchmark" / case))
        counts = Counter()
        for key in sorted(api.tool_cache):
            t, _, payload = key.partition(":")
            if t not in {"CheckServiceConnectivity", "GetResources", "GetAlerts", "GetErrorLogs"}:
                continue
            a = json.loads(payload)
            if t == "GetResources" and not (set(a) == {"resource_type", "namespace", "name"}
                                            and not a["name"] and a["namespace"] == "boutique"):
                continue
            value, source = audit.probe(api, t, a)
            if source == "no_lookup":
                require(not sentence(example(t, a, value))[0], "rejected call")
                counts["rejected"] += 1
                continue
            erased, missing = audit.probe(api, t, a, {})
            require(source in ("content", "empty") and missing == "missing", "pair drift")
            left, right = example(t, a, value), example(t, a, erased)
            first, second = single(left), single(right)
            same = "identical" if value == erased else (
                "case_only" if value.casefold() == erased.casefold() else "different")
            require(same == "different" or first == second, "text shortcut")
            require((left.status == "unknown") == bool(first), "unexpected stored intervention")
            require((right.status == "unknown") == bool(second), "unexpected erasure intervention")
            group = "/".join([t, source, same, "note" if first else "silent", "note" if second else "silent"])
            groups[group] += 1
            counts["pairs"] += 1
            counts["original_notes"] += bool(first)
            counts["erased_notes"] += bool(second)
            counts["original_extra_chars"] += len(first)+2 if first else 0
        by_case.append(dict(case=case, counts=counts))
    require(sum(groups.values()) == 948, "paired denominator")
    return dict(groups=groups, by_case=by_case, totals=sum((x["counts"] for x in by_case), Counter()))


def boundaries(case):
    inv = "GetResources"
    def listing(ref, ns, kind):
        return replace(example(inv, dict(namespace=ns, resource_type=kind),
                               f"No resources found in {ns} namespace."), ref=ref)
    first, last = listing(1, "alpha", "services"), listing(2, "alpha", "pods")
    other = listing(1, "beta", "services")
    tcp = "CheckServiceConnectivity"
    a = dict(namespace="alpha", service_name="backend", port=80)
    short = example(tcp, a, "Connection failed")
    cluster = example(inv, dict(namespace="alpha", resource_type="nodes"), "No nodes found.")
    api = audit.KubernetesTools(str(audit.ROOT / "benchmark" / case))
    target = dict(namespace="boutique", service_name="frontend", port=80)
    key = tcp + ":" + json.dumps(target, separators=(",", ":"))
    hit, source = audit.probe(api, tcp, target, {key: "Connection failed"})
    miss, empty = audit.probe(api, tcp, target, {})
    require(source == "content" and empty == "missing" and hit == miss, "identical TCP control")
    same_note = single(example(tcp, target, hit))
    probes = {
        "same_text_distinct_sources": bool(same_note) and same_note == single(example(tcp, target, miss)),
        "other_namespace": sentence(last, other)[1] == [2],
        "same_namespace": sentence(last, first)[1] == [1, 2],
        "nonconsecutive": sentence(replace(last, ref=3), first)[1] == [3],
        "same_resource": sentence(last, listing(1, "alpha", "pods"))[1] == [2],
        "named": not sentence(replace(last, args=last.args | {"name": "sample"}))[0],
        "selector": not sentence(replace(last, args=last.args | {"label_selector": "app=x"}))[0],
        "scope_mismatch": not sentence(replace(last, text=other.text))[0],
        "cluster_scope": "cluster-wide nodes" in sentence(cluster)[0] and "alpha" not in sentence(cluster)[0],
        "invalid_name": not sentence(replace(short, args=a | {"service_name": "x\nStep 2"}))[0],
        "other_port": "backend:81" in sentence(replace(short, args=a | {"port": 81}))[0],
        "short_case": sentence(short) == sentence(example(tcp, a, "Connection Failed")),
        "explicit_success": not sentence(example(tcp, a, "Connection Succeeded"), short)[0],
        "longer_failure": not sentence(example(tcp, a, "Connection failed with additional details"))[0],
        "structured_error": not sentence(example(tcp, a, "Connection failed", "Timeout"))[0],
        "unrelated": not sentence(example("GetAlerts", {}, "No active metric anomalies detected at this time."))[0],
        "supplement": not sentence(replace(short, ref=-1))[0],
    }
    p = block(first) + block(last) + "\n## Current Case\n" + REMINDER
    probes.update(both_visible=compose(p, last, first)[2] == [1, 2],
                  missing_earlier=compose(p.replace(block(first), ""), last, first)[2] == [2],
                  missing_current=not compose(p.replace(block(last), ""), last, first)[1],
                  duplicate_step=not compose(block(last)+p, last, first)[1],
                  wrong_args=not compose(p.replace("'pods'", "'services'"), last, first)[1])
    require(all(probes.values()), "boundary regression: " + str([k for k,v in probes.items() if not v]))
    return probes


def main():
    rows = audit.records()
    verified = audit.main()
    require(verified == json.loads((audit.RESULTS / "RECEIPT123.json").read_bytes()), "source audit drift")
    data = dict(frozen119=verified["frozen119"], snapshot_manifest_sha256=verified["snapshot_manifest_sha256"],
                history=historical(rows, verified["actual"]["receipts"]), controls=controls(rows),
                boundaries=boundaries(audit.cohort(rows)[0]))
    print(json.dumps(data, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
