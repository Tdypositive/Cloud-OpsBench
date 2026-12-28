"""Phase 58. Post-hoc, aggregate-only audit of the frozen blind comparison.

A citation localizes text. It does not expose reasoning or authorize a verdict.
No online import, new requests, labels in event parsing, or per-case output.
"""
from collections import Counter, defaultdict
import json
import re
from statistics import mean

from cdea_node_probe import age_bounds


def event_roles(event, status):
    """Bind both ends of a local temporal contrast to exact same-node offsets."""
    node = event["arguments"]["name"]
    spans = event["spans"]
    prefix = f'E{event["step"]}.'
    if (not node or event["tool"] != "DescribeResource" or event["status"] != "observed"
            or not spans or not spans[0]["text"].startswith("Events:")
            or not re.fullmatch(re.escape(prefix) + r"(0|[1-9][0-9]*)", spans[0]["id"])):
        raise ValueError("Unbound event section")
    offset = int(spans[0]["id"][len(prefix):])
    found = {}
    for span in spans:
        line = span["text"]
        if (span["id"] != prefix + str(offset) or len(line.splitlines(keepends=True)) != 1
                or (span is not spans[-1] and not line.endswith(("\r", "\n")))):
            raise ValueError("Noncontiguous or combined event lines")
        offset += len(line)
        if not re.search(r"\bNode(?:Not)?Schedulable\b", line):
            continue
        m = re.fullmatch(
            r"\s*Normal\s+(Node(?:Not)?Schedulable)\s+(\S+)"
            r"(?:\s+\(x[1-9]\d* over (?:\d+[dhms])+\))?\s+kubelet\s+Node\s+"
            + re.escape(node) + r"\s+status is now:\s+\1\s*", line)
        if not m or m[1] in found or age_bounds(m[2]) is None:
            raise ValueError("Ambiguous node event")
        found[m[1]] = (span["id"], age_bounds(m[2]))
    if status == "no_pair" and len(found) < 2:
        return None
    if len(found) != 2:
        raise ValueError("Missing direction evidence")
    yes, no = found["NodeSchedulable"], found["NodeNotSchedulable"]
    for old, new, direction in ((yes, no, "toward_disabled"), (no, yes, "toward_enabled")):
        if old[1][0] > new[1][1] and status == direction:
            return old[0], new[0]
    raise ValueError("Ambiguous order or disagreement with frozen snapshot")


def coverage(roles, refs, event):
    if roles is None:
        return "no_pair"
    old, new = roles
    if old in refs and new in refs:
        return "both"
    if new in refs:
        return "later_only"
    if old in refs:
        return "earlier_only"
    if any(s["id"] in refs for s in event["spans"]):
        return "other_section_line"
    return "outside_section"


def change(a, b):
    if a is None or b is None:
        return "both_abstain" if a is b else "to_abstain" if b is None else "from_abstain"
    obj = a["fault_object"] != b["fault_object"]
    cause = a["root_cause"] != b["root_cause"]
    return ("same", "mechanism", "object", "both")[2 * obj + cause]


def summarize(records):
    counts, shifts, citations, targets = Counter(), Counter(), Counter(), Counter()
    by_case = defaultdict(list)
    for case, a, b, left, right, kind, target in records:
        outcome = "gain" if right > left else "loss" if right < left else "right" if right else "miss"
        counts[outcome] += 1
        shifts[change(a, b) + "_" + outcome] += 1
        citations[kind + "_" + outcome] += 1
        if target:
            before = change(a, target) == "same"
            after = change(b, target) == "same"
            key = ("neither", "toward", "away", "kept")[2 * before + after]
            targets[key + "_" + outcome] += 1
        by_case[case].append(right - left)
    deltas = [mean(values) for values in by_case.values()]
    return dict(n=len(records), cases=len(deltas), transitions=counts, shifts=shifts,
                references=citations, target=targets, case_delta=mean(deltas) if deltas else None,
                improved=sum(v > 0 for v in deltas), declined=sum(v < 0 for v in deltas))


def audit(rows, samples, prior, fresh, judge):
    # Called after frozen plan, receipts, prior aggregate and ledger verification.
    from blind_node_review import INSTRUCTION, digest
    from blind_design import line_view
    from blind_review_scoring import bind

    answers, _ = bind(rows, prior + fresh)
    texts = {r["prompt_sha256"]: r.get("text") for r in prior + fresh}
    new = {r["prompt_sha256"] for r in fresh}
    groups, flow = defaultdict(list), Counter()
    valid = {"selected", "abstain"}
    for row, sample in zip(rows, samples, strict=True):
        case = tuple(row["case"])
        expanded, whole, _, lines = row["prompts"]
        if (case != tuple(sample["case"]) or row["status"] != sample["status"]
                or line_view(whole) != lines or not expanded.startswith(INSTRUCTION)):
            raise ValueError("Frozen input mismatch")
        body = json.loads(lines[len(INSTRUCTION):])
        event = body["observations"].pop()
        if body != json.loads(expanded[len(INSTRUCTION):]):
            raise ValueError("Pre-read evidence or candidate drift")
        roles = event_roles(event, row["status"])
        stratum = "ordered" if roles else "control"
        flow["planned_" + stratum] += 1
        for label, first, last in (("add", expanded, whole), ("split", whole, lines),
                                   ("combined", expanded, lines)):
            if first == last:
                flow[label + "_identical"] += 1
                continue
            k, j = digest(first), digest(last)
            sa, a, _ = answers.get(k, ("missing", None, False))
            sb, b, _ = answers.get(j, ("missing", None, False))
            if sa not in valid or sb not in valid:
                flow[label + "_excluded_" + sa + "_" + sb] += 1
                continue
            left = int(sa == "selected" and judge(case, a))
            right = int(sb == "selected" and judge(case, b))
            refs = set(json.loads(texts[j])["evidence_ids"])
            if sb == "abstain":
                kind = "abstain"
            elif label == "add":
                kind = "section" if event["spans"][0]["id"] in refs else "outside_section"
            else:
                kind = coverage(roles, refs, event)
            pair = (case, a, b, left, right, kind, sample.get("target"))
            groups[label + "_all"].append(pair)
            groups[label + "_" + stratum].append(pair)
            if {k, j} <= new:
                groups[label + "_fresh"].append(pair)
                groups[label + "_" + stratum + "_fresh"].append(pair)
    result = {k: summarize(v) for k, v in sorted(groups.items())}
    return dict(flow=flow, groups=result)
