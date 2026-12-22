"""Prospective offline comparison designs. Historical dispatch order stays frozen."""
from collections import defaultdict
import json
import re

from blind_node_review import ARMS, INSTRUCTION, digest, dump, requests

VERSION = "case-rounds-v1"


def blocked_requests(samples, *, width=len(ARMS)):
    """Round-robin trajectories within cases, interleave observation strata.

    Group identifiers are used only for equality. Neither outcome, ranking nor
    reference answers enter the schedule. Status stratification is offline only.
    """
    bank = dict(requests(samples))
    cases = defaultdict(list)
    for row in samples:
        prompts = row["prompts"]
        if len(prompts) != width:
            raise ValueError("Incomplete input block")
        keys = sorted({digest(p) for p in prompts})
        token = digest(dump([VERSION, keys]))
        inside = sorted(keys, key=lambda k: digest(dump([VERSION, "within", token, k])))
        cases[tuple(row["case"])].append((token, inside, row["status"]))

    rounds = defaultdict(lambda: defaultdict(list))
    for blocks in cases.values():
        for visit, (token, inside, stratum) in enumerate(sorted(blocks)):
            rounds[visit][stratum].append((token, inside))
    output = {}
    for visit in sorted(rounds):
        positions = []
        for group in rounds[visit].values():
            for turn, (token, inside) in enumerate(sorted(group)):
                positions.append((turn, token, inside))
        for _, _, inside in sorted(positions):
            for key in inside:
                output.setdefault(key, bank[key])
    if output != bank:
        raise ValueError("Input changed during grouping")
    return list(output.items())


def completion(samples, keys):
    """Count complete input blocks only. Never impute a model response."""
    seen = set(keys)
    rows = [s for s in samples if all(digest(p) in seen for p in s["prompts"])]
    return dict(blocks=len(rows), cases=len({tuple(s["case"]) for s in rows}),
                strata=len({s["status"] for s in rows}))


def line_view(prompt):
    """Change only span boundaries in the appended Events section.

    Keep all lines, including headers, empty histories, unrelated events and
    exact line endings. An ID is an offset within the original tool response.
    """
    if not prompt.startswith(INSTRUCTION):
        raise ValueError("Unknown comparison schema")
    body = json.loads(prompt[len(INSTRUCTION):])
    event = body["observations"][-1]
    source, = event["spans"]
    if (event.get("status") != "observed" or event.get("tool") != "DescribeResource"
            or not source["text"].startswith("Events:") or set(source) != {"id", "text"}):
        raise ValueError("Not a frozen event section")
    prefix = f'E{event["step"]}.'
    if not re.fullmatch(re.escape(prefix) + r"(0|[1-9][0-9]*)", source["id"]):
        raise ValueError("Event step and source offset disagree")
    offset = int(source["id"][len(prefix):])
    spans = []
    for line in source["text"].splitlines(keepends=True):
        spans.append(dict(id=prefix+str(offset), text=line))
        offset += len(line)
    event["spans"] = spans
    ids = [s["id"] for obs in body["observations"] for s in obs["spans"]]
    if len(ids) != len(set(ids)) or "".join(s["text"] for s in spans) != source["text"]:
        raise ValueError("Lost source identity")
    return INSTRUCTION + dump(body)


def preview(samples, sent):
    """Freeze an alternative order for future use and stress every single lost reply."""
    bank = requests(samples)
    blocked = blocked_requests(samples)
    if not 0 < sent <= len(bank):
        raise ValueError("Unexpected prefix")
    for name, plan in (("historical", bank), ("grouped", blocked)):
        keys = [key for key, _ in plan]
        losses = [completion(samples, keys[:i]+keys[i+1:sent])["blocks"] for i in range(sent)]
        print("BLOCK", name, dump(dict(plan=digest(dump(keys)), unique=len(keys),
              prefix=completion(samples, keys[:sent]), full=completion(samples, keys),
              single_loss_min=min(losses), single_loss_max=max(losses))))
    old = [s["prompts"][-1] for s in samples]
    new = [line_view(p) for p in old]
    if set(dict(bank)) != set(dict(blocked)):
        raise ValueError("Changed input inventory")
    print("BLOCK lines", dump(dict(changed=sum(a!=b for a,b in zip(old,new)),
          original_bytes=sum(len(p.encode()) for p in old), new_bytes=sum(len(p.encode()) for p in new),
          spans=sum(len(json.loads(p[len(INSTRUCTION):])["observations"][-1]["spans"]) for p in new),
          plan=digest(dump([digest(p) for p in new])))))
