"""Offline request-boundary audit. No SDK client, network or grading."""
from collections import Counter, defaultdict
from contextlib import nullcontext, redirect_stdout, redirect_stderr
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import question_routing as routing
from native_treatment import execute
from shared_output_protocol import AUTO_MARKER


def digest(text):
    return sha256(text.encode()).hexdigest()


def receipts(prompt):
    if AUTO_MARKER not in prompt:
        return []
    rows = json.loads(prompt.rsplit(AUTO_MARKER, 1)[1])
    assert len({r["ref"] for r in rows}) == len(rows)
    assert all(r["ref"] < 0 for r in rows)
    return rows


def key(r):
    return routing.signature((0, r["tool"], r["arguments"], digest(r["observation"])))


def changed_histories():
    selected = []
    source, compare = routing.histories, routing.compare
    current = None

    def histories(*args, **kwargs):
        nonlocal current
        for row in source(*args, **kwargs):
            current = row[0]
            yield row

    def collect(on, off, stats, steps):
        result = compare(on, off, stats, steps)
        if result[0]:
            journal = [json.loads(s) for s in current.with_name("model.jsonl").read_text().splitlines()]
            for r, step in zip(journal, steps, strict=True):
                original = r.get("prompt") or step.get("prompt")
                r["verified"] = (original if original and digest(original) == r.get("prompt_sha256")
                                 else None)
            case = "boutique/" + "/".join(routing.locate(current))
            x, y = (Counter(map(routing.signature, a[1])) for a in (on, off))
            selected.append((case, journal, x-y, y-x))
        return result

    with patch.object(routing, "histories", histories), patch.object(routing, "compare", collect):
        routing.main()
    assert len(selected) == 4
    return selected


class EndOfArchive(BaseException):
    pass


def replay(case, journal, enabled):
    prompts = []

    def create(**kwargs):
        if len(prompts) >= len(journal):
            raise EndOfArchive
        record = journal[len(prompts)]
        assert len(kwargs["messages"]) == 1
        prompts.append(kwargs["messages"][0]["content"])
        # Fixed recorded outputs are inputs for exercising the request builder.
        # They are never attributed to the changed prompts as model behavior.
        return NS(id=record["response_id"], model=record["model"],
                  usage=NS(model_dump=lambda **kw: record["usage"]),
                  choices=[NS(finish_reason=record["finish_reason"],
                              message=NS(content=record["text"]))])

    policy = nullcontext() if enabled else patch.object(
        routing.goals, "diagnostic_question_plan", return_value=None)
    with TemporaryDirectory() as folder, policy, (Path(folder)/"log").open("w") as log, \
            redirect_stdout(log), redirect_stderr(log):
        try:
            execute(routing.REPO, case, Path(folder)/"result", cdea=True, asrs=False,
                    settings=dict(tools=200, models=200, diagnostic_tokens=4096, review_tokens=16384),
                    model=journal[0]["model"], temperature=0.0, qwen=False,
                    sdk=NS(chat=NS(completions=NS(create=create))), stateful_cdea=True)
        except EndOfArchive:
            pass
    assert len(prompts) == len(journal)
    return prompts


def measure(prompts, wanted, label, stats):
    counts = stats[label]
    counts["requests"] += len(prompts)
    counts["prompt_bytes"] += sum(len(p.encode()) for p in prompts)
    peak = Counter()
    known = {}
    for prompt in prompts:
        rows = receipts(prompt)
        now = Counter()
        for row in rows:
            k = key(row)
            assert known.setdefault(row["ref"], k) == k
            now[k] += 1
            if now[k] <= wanted[k]:
                size = len(json.dumps(row["observation"], ensure_ascii=False).encode())-2
                counts["appearances"] += 1
                counts["serialized_bytes"] += size
                if now[k] > peak[k]:
                    counts["first_bytes"] += size
                    stats[label+"_tools"][row["tool"]] += 1
                else:
                    counts["repeat_bytes"] += size
        peak |= now
    counts["exact"] += sum((peak & wanted).values())
    counts["unmatched"] += sum((wanted - peak).values())
    counts["total_auto_refs"] += len(known)
    return peak


def main():
    stats = defaultdict(Counter)
    for case, journal, on, off in changed_histories():
        archived = [r["verified"] for r in journal if r["verified"]]
        stats["pair"]["unverified_archive"] += len(journal) - len(archived)
        a = replay(case, journal, True)
        b = replay(case, journal, False)
        stats["pair"]["different_requests"] += sum(x != y for x, y in zip(a, b, strict=True))
        stats["pair"]["different_traces"] += a != b
        stats["pair"]["identical_to_archive_on"] += sum(digest(x) == y.get("prompt_sha256") for x,y in zip(a, journal))
        stats["pair"]["identical_to_archive_off"] += sum(digest(x) == y.get("prompt_sha256") for x,y in zip(b, journal))
        aa = measure(a, on, "on", stats)
        bb = measure(b, off, "off", stats)
        for label, targets, own, other in (("on", on, aa, bb), ("off", off, bb, aa)):
            stats["exclusive"][label] += sum((targets & (own-other)).values())
            stats["other_arm"][label] += sum((targets & other).values())
            if len(archived) == len(journal):
                measure(archived, targets, "archive_"+label, stats)
            own_prompts, alternate = (a,b) if label == "on" else (b,a)
            remaining = targets.copy()
            seen = set()
            for i, p in enumerate(own_prompts):
                for row in receipts(p):
                    ref, k = row["ref"], key(row)
                    if ref in seen or not remaining[k]:
                        continue
                    seen.add(ref)
                    remaining[k] -= 1
                    raw = row["observation"]
                    if not raw.strip():
                        continue
                    copies = [j for j, q in enumerate(alternate)
                              if raw in q.split(AUTO_MARKER, 1)[0]]
                    kind = ("at_or_before" if copies and min(copies) <= i else
                            "later" if copies else "not_verbatim")
                    stats[label+"_other_body"][kind] += 1
    for name, counts in sorted(stats.items()):
        print("DELIVERY", name, json.dumps(counts, sort_keys=True))
    assert stats["on"]["exact"] + stats["on"]["unmatched"] == 4
    assert stats["off"]["exact"] + stats["off"]["unmatched"] == 16


if __name__ == "__main__":
    main()
