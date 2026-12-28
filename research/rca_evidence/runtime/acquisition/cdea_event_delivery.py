"""Opt-in observation delivery. No diagnosis, ranking, or submission decisions."""
import json
import re

from cdea_node_probe import opportunity
from cdea_placement_contrast import comparisons
from native_cdea_acquisition import new_native_receipt
from observation_helpers import resource_type

TRIGGER = "scoped_node_history"
MARKER = "\n\n## CDEA node event excerpts (source IDs and exact lines)\n"


def event_view(entry, raw):
    """Bind the section to one observed node, keeping empty histories and original offsets."""
    args = entry["args"]
    name = args.get("name")
    if (entry["status"] != "observed" or entry.get("error") or not isinstance(raw,str)
            or entry["tool"]!="DescribeResource" or resource_type(args)!="nodes"
            or not name or re.findall(r"(?m)^Name:[ \t]*(\S+)[ \t]*$",raw)!=[name]):
        return None
    starts = [m.start() for m in re.finditer(r"(?m)^Events:[ \t]*",raw)]
    if len(starts)!=1:
        return None
    start, = starts
    ref = entry["step"]
    spans = []
    for line in raw[start:].splitlines(keepends=True):
        spans.append(dict(id=f"E{ref}.{start}",text=line))
        start += len(line)
    return dict(ref=ref,tool=entry["tool"],arguments=args,spans=spans)


def joint_witness(decision, source, plan, views):
    """A new joint cover is a contrast to investigate, even if local mechanisms are verified."""
    if (decision.get("tier")!="verified" or decision.get("step")!=source
            or decision.get("reason")!="current_native_local_key_progress" or source not in plan["refs"]):
        return False
    current = {w["candidate"] for w in decision.get("witnesses",())
               if w.get("ref")==source and w.get("condition")=="M" and w.get("verdict")=="supported"}
    matches = [v for v in views if v["candidate_scope"]==plan["scope"]]
    if len(matches)!=1 or not matches[0]["joint_cover_without_singleton"]:
        return False
    rel = matches[0]["displayed_relations"]
    return (source in rel["basis_refs"] and rel["initiating_change"]=="unknown" and
            any(len(set(group))>=2 and set(group)<=current for group in rel["joint_covers"]))


def advance(acquisition, history, remaining, decision, *, complete_joint=True):
    """Run the existing chain first. Admit one new observation on a fresh, non-yield turn."""
    from adaptive_intervention import run_ordinary_acquisition
    ledger = acquisition.ledger
    fresh = (history and ledger.entries
             and ledger.entries[-1]["step"]==history[-1].step_id
             and new_native_receipt(ledger, acquisition.registry))
    ordinary = run_ordinary_acquisition(acquisition,history,remaining,decision)
    if not fresh:
        return ordinary
    plan = opportunity(ledger, acquisition.registry)
    if not plan:
        return ordinary
    if decision["mode"]=="yield" and (not complete_joint or ordinary is not None or
            not joint_witness(decision, history[-1].step_id, plan, comparisons(ledger,ledger.evaluated))):
        return ordinary
    record = dict(source_step=history[-1].step_id,trigger=TRIGGER,mode=decision["mode"],
                  allow_placement_continuation=False, selected_basis=dict(
                      basis_refs=plan["refs"], scope=plan["scope"],role=TRIGGER))
    acquisition.records.append(record)
    read = acquisition._dispatch(record, remaining, plan["wire"])
    if read is None:
        return ordinary
    record.update(read=read,status=read["status"])
    return ordinary or read


def split_observations(ledger, records, automatic):
    """Keep unabridged evidence in the ledger. Never mark a partial raw receipt as fully visible."""
    refs = {r["read"]["receipt"]["step"] for r in records if r.get("trigger")==TRIGGER
            and (r.get("read") or {}).get("receipt")}
    keep, views = [], []
    entries = {e["step"]:e for e in ledger.entries}
    for row in automatic:
        ref = row["ref"]
        view = event_view(entries[ref],ledger.raw(ref)) if ref in refs else None
        if view is None:
            keep.append(row)
        else:
            views.append(view)
    return keep, views


def render(views):
    return MARKER+json.dumps(views,ensure_ascii=False,separators=(",",":")) if views else ""


def verify(trace, ledger, observations, advice, enabled):
    """Rebuild each projected receipt from the saved observation at its first eligible request."""
    entries = {e["step"]:e for e in ledger}
    raw = {o["step"]:o["observation"] for o in observations}
    expected = {}
    for rec in advice:
        if rec.get("trigger")!=TRIGGER:
            continue
        if not enabled:
            raise ValueError("Unexpected node intervention")
        receipt = (rec.get("read") or {}).get("receipt")
        if not receipt:
            continue
        ref = receipt["step"]
        source = rec["source_step"]
        if (ref>=0 or entries.get(ref)!=receipt or ref in expected or
                source not in entries or not 0 < source < len(trace["steps"])):
            raise ValueError("Unbound node history receipt")
        expected[ref] = (source,event_view(receipt,raw[ref]))
    for index,step in enumerate(trace["steps"],1):
        views = [view for source,view in expected.values() if source<index and view is not None]
        message = step["prompt"]
        if (message.count(MARKER)!=int(bool(views))
                or (views and render(views) not in message)):
            raise ValueError("Missing or altered node event excerpt")
