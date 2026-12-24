"""Phase 59 preview. Build two views from immutable inputs only. No model or scorer."""
from copy import deepcopy
import json

from blind_event_attribution import event_roles

NOTICE = ("Observation excerpts may omit lines. Absence is not evidence against an explanation. "
          "Cite only visible span ids.")
VERSION = "event-earlier-row-v1"


def views(body, status):
    """Preserve all IDs, raw texts and candidate order except the one withheld span."""
    reduced = deepcopy(body)
    event = reduced["observations"][-1]
    roles = event_roles(event, status)
    if roles is not None:
        older, newer = roles
        spans = event["spans"]
        ids = [s["id"] for obs in body["observations"] for s in obs["spans"]]
        if len(ids) != len(set(ids)):
            raise ValueError("Non-unique source id")
        index, = [i for i, s in enumerate(spans) if s["id"] == older]
        removed = spans.pop(index)
        if not any(s["id"] == newer for s in spans):
            raise ValueError("Later event lost")
        recovered = deepcopy(reduced)
        recovered["observations"][-1]["spans"].insert(index, removed)
        if recovered != body:
            raise ValueError("Additional evidence drift")
    return reduced, body


def materialize(rows):
    from blind_design import blocked_requests
    from blind_node_review import INSTRUCTION, digest, dump

    planned = []
    cases = set()
    controls = set()
    changed = 0
    for row in rows:
        original = row["prompts"][-1]
        if not original.startswith(INSTRUCTION):
            raise ValueError("Unexpected instruction")
        body = json.loads(original[len(INSTRUCTION):])
        if "observation_scope" in body:
            raise ValueError("Existing scope instruction")
        prompts = [INSTRUCTION + dump(dict(v, observation_scope=NOTICE)) for v in views(body, row["status"])]
        recovered = json.loads(prompts[1][len(INSTRUCTION):])
        del recovered["observation_scope"]
        if INSTRUCTION + dump(recovered) != original:
            raise ValueError("Re-encoding changed source")
        equal = prompts[0] == prompts[1]
        if equal != (row["status"] == "no_pair"):
            raise ValueError("Invalid control")
        (controls if equal else cases).add(tuple(row["case"]))
        changed += int(not equal)
        planned.append(dict(case=row["case"], status=row["status"], prompts=prompts))
    bank = blocked_requests(planned, width=2)
    slots = [[digest(p) for p in r["prompts"]] for r in planned]
    if len(bank) != len(planned) + changed:
        raise ValueError("Unexpected cross-prefix duplication")
    order = [k for k, _ in bank]
    rank = {k: i for i, k in enumerate(order)}
    if any(abs(rank[a] - rank[b]) != 1 for a, b in slots if a != b):
        raise ValueError("Separated pair")
    plan = dict(version=VERSION, slots=slots, order=order)
    summary = dict(version=VERSION, plan=digest(dump(plan)), ordered=changed,
                ordered_cases=len(cases), controls=len(planned)-changed,
                control_cases=len(controls), unique=len(bank),
                reduced_first=sum(rank[a] < rank[b] for a, b in slots),
                full_first=sum(rank[a] > rank[b] for a, b in slots),
                prompt_bytes=sum(len(p.encode()) for _, p in bank))


    return planned, bank, summary


def preview(rows):
    return materialize(rows)[2]
