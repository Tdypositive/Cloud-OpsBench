"""Phase 65. Deterministic prompts and offline scoring, no model client."""
from collections import Counter, defaultdict
from itertools import combinations
from statistics import mean
import json

from blind_event_coverage import require
from blind_event_evidence import receipt, orders
from blind_event_preview import NOTICE
from blind_node_review import INSTRUCTION, digest, dump, unique_object
from branch_ledger import digest as payload_digest
from evidence_binding import evaluate

KINDS = ("target", "masked", "opposite", "natural")
ROTATION = ("ABC", "BCA", "CAB", "ACB", "CBA", "BAC")
WIDE = INSTRUCTION.replace("one to three", "one to seven")
STRUCTURED = INSTRUCTION.split("If one explanation")[0] + (
    "Choose the best supported candidate id or null if indistinguishable. "
    "Return JSON with exactly choice, joint, event, target_direction. "
    "Each field independently allows null for unknown. "
    "joint: {members:[candidate ids],sources:[receipt ids]} for constraints that together "
    "block all displayed nodes but none alone. Use only necessary pre-event receipts (1 to 5). "
    "event: {node:name,state:label,lines:[visible span ids]} from the last observation only. "
    "Use enabled or disabled for a single row, toward_enabled or toward_disabled for two "
    "strictly ordered rows on the same node, older first. Excerpts may omit lines. "
    "target_direction: toward_enabled or toward_disabled only if those two visible rows "
    "establish that change on the named check_target. Otherwise use null. "
    "Neither constraint coverage nor event order alone proves the incident trigger.\n"
)


def prompts(body, focus):
    require(set(body) == {"question", "candidates", "observations"} and focus, "Bad view")
    base = dump(dict(body, observation_scope=NOTICE))
    rows = body["observations"]
    visible = [dict(r, receipt=receipt(r)) for r in rows[:-1]] + rows[-1:]
    structured = dict(body, observations=visible, check_target=focus)
    result = {"A": INSTRUCTION + base, "B": WIDE + base, "C": STRUCTURED + dump(structured)}
    original = json.loads(result["C"][len(STRUCTURED):])
    del original["check_target"]
    for r in original["observations"][:-1]:
        handle = r.pop("receipt")
        require(receipt(r) == handle, "Wrong receipt handle")
    require(original == body and WIDE != INSTRUCTION, "Prompt drift")
    return result


def payload(text):
    return dict(model="qwen3.8-flash", temperature=0, max_tokens=16384,
                response_format={"type": "json_object"}, messages=[dict(role="user", content=text)])


def schedule(rows):
    keys = [digest(dump(row["body"])) for row in rows]
    require(len(keys) == len(set(keys)), "Duplicate visible input")
    blocks = sorted(zip(keys, rows), key=lambda v: (KINDS.index(v[1]["kind"]), digest("v65:" + v[0])))
    slots = []
    for i, (_, row) in enumerate(blocks):
        versions = prompts(row["body"], row["focus"])
        for arm in ROTATION[i % len(ROTATION)]:
            text = versions[arm]
            slots.append((row, arm, digest(text), payload_digest(payload(text))))
    require(len({s[2] for s in slots}) == len({s[3] for s in slots}) == len(slots), "Duplicate request")
    return slots


def manifest(slots):
    """Public output contains commitments only, no per-input keys or ranks."""
    out = {}
    for name, kinds in (("main", KINDS[:1]), ("stress", KINDS[1:]), ("all", KINDS)):
        group = [s for s in slots if s[0]["kind"] in kinds]
        positions = {arm: [sum(s[1] == arm for s in group[i::3]) for i in range(3)] for arm in "ABC"}
        sizes = [len(prompts(r["body"], r["focus"])[a].encode()) for r, a, _, _ in group]
        out[name] = dict(count=len(group), cases=len({s[0]["case"] for s in group}),
                         positions=positions, order=digest(dump([s[2] for s in group])),
                         payloads=payload_digest([s[3] for s in group]),
                         prompt_bytes=sum(sizes), largest=max(sizes, default=0))
    return out


def invalid(code):
    return dict(status=code, choice=None, compliant=False, event_refs=None)


def parse(row, arm, text):
    """A recoverable first choice is kept separate from an invalid evidence claim."""
    if text is None:
        return invalid("missing")
    try:
        reply = json.loads(text, object_pairs_hook=unique_object)
    except (TypeError, ValueError, RecursionError):
        return invalid("format")
    keys = {"choice", "evidence_ids"} if arm in "AB" else {"choice", "joint", "event", "target_direction"}
    if not isinstance(reply, dict) or set(reply) != keys:
        return invalid("format")
    body = row["body"]
    choices = {p["id"]: p for p in body["candidates"]}
    pick = reply["choice"]
    if pick is not None and (not isinstance(pick, str) or pick not in choices):
        return invalid("invalid_choice")
    result = dict(status="selected" if pick is not None else "abstain", choice=pick)
    event = body["observations"][-1]
    visible = {s["id"] for r in body["observations"] for s in r["spans"] if s["text"].strip()}
    event_ids = {s["id"] for s in event["spans"]}
    if arm in "AB":
        refs = reply["evidence_ids"]
        cap = 3 if arm == "A" else 7
        ok = refs == [] if pick is None else (
            isinstance(refs, list) and 1 <= len(refs) <= cap
            and all(isinstance(x, str) and x in visible for x in refs)
            and len(set(refs)) == len(refs))
        return dict(result, compliant=ok, event_refs=len(event_ids.intersection(refs)) if ok else None)
    joint = row["audit"].score(reply["joint"], 5)
    claim, direction = reply["event"], reply["target_direction"]
    check = evaluate(row["expected"], row["source"], body, claim)
    truth = {"supports": "toward_disabled", "challenges": "toward_enabled"}.get(check["answer"])
    local = check["local"]
    if direction is None:
        outcome = "unknown"
    elif direction not in ("toward_enabled", "toward_disabled"):
        outcome = "invalid"
    elif direction == truth:
        outcome = "verified"
    elif check["relation"] == "other_request":
        outcome = "cross_object"
    elif truth is None:
        outcome = "unsupported"
    else:
        outcome = "reversed"
    ok = (joint in ("unknown", "shortest", "redundant", "irreducible_longer")
          and local in ("single", "supports", "challenges", "unknown")
          and outcome in ("unknown", "verified"))
    refs = 0 if claim is None else len(claim["lines"]) if local in ("single","supports","challenges") else None
    return dict(result, joint=joint, local=local, direction=outcome, compliant=ok, event_refs=refs)


def case_mean(values):
    """First average siblings within a prefix, then prefixes within a case."""
    grouped = defaultdict(lambda: defaultdict(list))
    for r, x in values:
        grouped[r["case"]][r["prefix"]].append(x)
    return mean(mean(mean(v) for v in g.values()) for g in grouped.values()) if grouped else None


def difference(records):
    # Each record is (row, left, right), missing values are unknown in [0,1].
    complete = [(r, b-a) for r, a, b in records if a is not None and b is not None]
    return dict(planned=len(records), complete=len(complete),
                primary=case_mean((r, (b or 0)-(a or 0)) for r, a, b in records),
                matched=case_mean(complete),
                lower=case_mean((r, (b or 0)-(1 if a is None else a)) for r, a, b in records),
                upper=case_mean((r, (1 if b is None else b)-(a or 0)) for r, a, b in records))


def transition(lead, status, score):
    if lead is None:
        return "unlinked"
    if score is None:
        return "unscorable"
    if status == "abstain":
        return "right_abstain" if lead else "wrong_abstain"
    return ("right_kept" if score else "right_lost") if lead else ("corrected" if score else "still_wrong")


def score(slots, responses, judge):
    """Only validated, closed batches may call this with real responses.
    Each record is bound to its prompt and payload. Missing slots stay missing.
    """
    expected = {key: pid for _, _, key, pid in slots}
    received = {}
    for rec in responses:
        key = rec["prompt_sha256"]
        require(key in expected and key not in received and expected[key] == rec["payload_sha256"],
                "Response identity mismatch")
        received[key] = rec["text"]
    grid, counts, deltas = defaultdict(dict), defaultdict(Counter), {}
    for r, arm, key, _ in slots:
        result = parse(r, arm, received.get(key))
        status, pick = result["status"], result["choice"]
        y = None
        if status == "selected":
            y = int(judge(r["case"], next(p for p in r["body"]["candidates"] if p["id"] == pick)))
        elif status == "abstain":
            y = 0
        lead = judge(r["case"], r["lead"]) if r["lead"] is not None else None
        bucket = counts[r["kind"] + "_" + arm]
        bucket[status] += 1
        bucket["right"] += y or 0
        bucket["compliant"] += result["compliant"]
        bucket[transition(lead, status, y)] += 1
        for field in ("joint", "local", "direction", "event_refs"):
            if field in result:
                bucket[field + "_" + str(result[field])] += 1
        grid[r["kind"], r["uid"]][arm] = r, y, pick
    targets = {g["A"][0]["prefix"]: g for (k, _), g in grid.items() if k == "target"}
    for kind in KINDS:
        batch = [g for (k, _), g in grid.items() if k == kind]
        if not batch:
            continue
        for arm in "ABC":
            counts[kind+"_"+arm]["case_accuracy"] = case_mean((g[arm][0], g[arm][1] or 0) for g in batch)
            if kind != "target":
                paired = [(g[arm], targets[g[arm][0]["prefix"]][arm]) for g in batch]
                item = difference([(s[0], t[1], s[1]) for s, t in paired])
                picks = [(s[2], t[2]) for s, t in paired if s[2] is not None and t[2] is not None]
                item.update(both_selected=len(picks), changed=sum(x != y for x, y in picks))
                deltas[kind+"_"+arm+"_vs_target"] = item
        for a, b in combinations("ABC", 2):
            deltas[kind+"_"+b+"_minus_"+a] = difference([(g[a][0], g[a][1], g[b][1]) for g in batch])
    return dict(counts=dict(counts), contrasts=deltas)
