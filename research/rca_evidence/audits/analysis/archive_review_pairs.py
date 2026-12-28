"""Development only. Pair archived first numbered reviews with drafts before scoring."""
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
import sys

from adapters import REPO
from ledger import restore
from score_frozen_gates import locate, verify


def read(path):
    return json.loads(path.read_text())


def journal(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def reply(text):
    if not isinstance(text, str):
        return {}
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text.strip(), re.I | re.S)
    try:
        result = json.loads(fence[1] if fence else text)
    except ValueError:
        return {}
    return result if isinstance(result, dict) else {}


def identity(row):
    return row["fault_object"], row["root_cause"]


def received(row):
    return (row.get("status") == "received" and row.get("response_id")
            and row.get("model") and row.get("prompt_sha256")
            and (row.get("usage") or {}).get("total_tokens", 0) > 0)


def classify(raw, event, draft, prefix):
    """Require agreement between raw response, parsed event, candidate and evidence."""
    verdict = raw.get("verdict")
    if verdict not in ("supported", "unknown", "conflict") or event.get("verdict") != verdict:
        return "unvalidated", None
    if verdict != "supported":
        return verdict, None
    cid = raw.get("candidate_id")
    selected = event.get("reviewed_candidate") or {}
    if not isinstance(cid, str) or cid not in {f"C{i+1}" for i in range(len(draft))}:
        return "bad_binding", None
    rank = int(cid[1:]) - 1
    if (selected.get("id", event.get("candidate_id")) != cid
            or (selected and identity(selected) != identity(draft[rank]))):
        return "bad_binding", None
    evidence = event.get("evidence") or []
    if not evidence or sorted(raw.get("evidence_ids") or []) != sorted(e["id"] for e in evidence):
        return "bad_reference", None
    observations = {s["step_id"]: s.get("observation") or "" for s in prefix if s["action_type"] == "tool"}
    for e in evidence:
        start, end = e["start"], e["end"]
        obs = observations.get(e["step"], "")
        if (not 0 <= start < end <= len(obs) or obs[start:end] != e["quote"]
                or e["id"] != f"E{e['step']}.{start}"):
            return "bad_span", None
    return ("agree" if rank == 0 else "alternate"), rank


def extract(path, counts):
    separate = path.name == "review.jsonl"
    parent = path.parent / "native" if separate else path.parent
    trace = parent / "trace.json"
    model = parent / "model.jsonl"
    if not separate:
        rows = read(path)
        if not rows or "review_attempts" not in rows[0]:
            counts["no_first_numbered_event"] += 1
            return
        event = rows[0]
    case = locate(trace)
    if not case or not trace.exists() or not model.exists():
        counts["unlinked"] += 1
        return
    t = read(trace)
    if t.get("local_fixture") or t.get("system_name") != "boutique":
        counts["non_native"] += 1
        return
    calls = journal(model)
    steps = t["steps"]
    if separate:
        result = read(path.with_name("result.json"))
        assert result["case"] == "boutique/" + "/".join(case)
        detail = result["review"]
        event = detail.get("review") or detail
        attempts = journal(path)
        assert len(attempts) == 1
        n = len(steps)
        draft = steps[-1]["action_input"]["top_3_predictions"]
        assert steps[-1]["action_type"] == "submit" and result["native"]["predictions"] == draft
        lead = detail.get("lead")
        final = None
    else:
        n = event["round"]
        draft = event["draft"]["top_3_predictions"]
        lead = event.get("lead_candidate")
        numbers = [a["model_call"] for a in event["review_attempts"]]
        if not numbers or numbers != list(range(n+1, n+1+len(numbers))) or numbers[-1] > len(calls):
            counts["partial_journal"] += 1
            return
        attempts = [calls[i-1] for i in numbers]
        final = (t.get("final_answer") or {}).get("top_3_predictions") if t.get("decision") == "accept" else None
    if (not 1 <= n <= min(len(calls), len(steps)) or not all(received(r) for r in calls[:n]+attempts)
            or any(r["text"] != s.get("raw_model_output") for r, s in zip(calls[:n], steps[:n]))):
        counts["unaligned"] += 1
        return
    if lead and identity(lead) != identity(draft[0]):
        counts["lead_mismatch"] += 1
        return
    # Bind the original submission even when a later internal action replaced the trace input.
    raw_draft = reply(calls[n-1]["text"].rsplit("Action Input:", 1)[-1])
    if raw_draft.get("top_3_predictions") != draft:
        counts["draft_mismatch"] += 1
        return
    row = attempts[-1]
    raw = reply(row["text"]) if row.get("finish_reason") == "stop" else {}
    decision, rank = classify(raw, event, draft, steps[:n-1])
    later = [] if separate else calls[n+len(attempts):]
    if not separate:
        assert t.get("decision") in ("accept", "abstain")
        assert all(received(a) for a in later)
        if final:
            assert steps[-1]["action_type"] == "submit"
            assert identity(final[0]) == identity(steps[-1]["action_input"]["top_3_predictions"][0])
    return dict(case=case, path=trace, n=n, draft=draft, final=final,
                later_tokens=sum(a["usage"]["total_tokens"] for a in later),
                later_calls=len(later), later_tools=sum(s["action_type"] == "tool" for s in steps[n:]),
                kind="separate" if separate else "embedded", verdict=decision, rank=rank,
                review_ids=[a["response_id"] for a in attempts], draft_id=calls[n-1]["response_id"],
                tokens=sum(a["usage"]["total_tokens"] for a in attempts), model=row["model"])


def collect(root):
    counts = Counter()
    rows, seen = [], set()
    files = {"reviews.json", "submission_reviews.json", "review.jsonl"}
    for path in sorted(p for p in root.rglob("*") if p.name in files):
        counts["files"] += 1
        row = extract(path, counts)
        if row is None:
            continue
        if seen.intersection(row["review_ids"]):
            counts["duplicate"] += 1
            continue
        seen.update(row["review_ids"])
        row["path"] = str(row["path"].relative_to(root))
        rows.append(row)
        counts["included"] += 1
    print("PAIR flow", dict(counts))
    print("PAIR checks", Counter((r["kind"], r["verdict"]) for r in rows))
    return rows


def panel(root):
    """Capture the exact comparison prompt before the local mock supplies any answer."""
    from unittest.mock import patch
    import review_boundary_controls as controls
    from review_sensitivity import screen, synthetic
    from knowledge_path_audit import histories
    index = {tuple(a["response_id"] for a in journal(path.with_name("model.jsonl"))): path
             for path, _, _ in histories(root, Counter(), include_path=True)}
    archived = [r for name in ("model.jsonl", "review.jsonl")
                for p in root.rglob(name) for r in journal(p) if received(r)]
    hashes = {r["prompt_sha256"] for r in archived}
    rows = []
    for case, calls, draft in screen(defaultdict(Counter)):
        path = index[tuple(a["response_id"] for a in calls)]
        assert case == "boutique/" + "/".join(locate(path))
        with patch.object(controls, "digest", lambda p: sha256(p.encode()).hexdigest()):
            prompts = controls.run(case, calls, draft, "match", synthetic, Counter())
        rows.append(dict(case=locate(path), path=str(path.relative_to(root)), draft=draft,
                         digest=prompts[-1], match=prompts[-1] in hashes))
    print("PAIR archive", len(archived), "distinct_prompts", len(hashes),
          "panel_distinct", len({r["digest"] for r in rows}), "panel_hits", sum(r["match"] for r in rows))
    return rows


def observed_sets(root, rows):
    """Rebuild only the observable rival set. Never supply the draft or score to the generator."""
    from types import SimpleNamespace
    from adapters import engine
    with engine(REPO) as rt:
        from evidence_ledger import EvidenceLedger
        from asrs_snapshot import evaluate_snapshot_candidates
        rules = rt.component.load_rules()
        for r in rows:
            trace = read(root/r["path"])
            ledger = EvidenceLedger(trace["metadata"]["namespace"])
            for step in trace["steps"][:r["n"]-1]:
                if step["action_type"] == "tool":
                    ledger.append(SimpleNamespace(**step))
            pool = []
            for c, info in evaluate_snapshot_candidates(ledger, [], rt.component, rules, observable=True):
                assert info["candidate_source"] == "observed"
                cause, obj = c.identity.split("@", 1)
                pool.append(dict(root_cause=cause, fault_object=obj,
                                 flags=[c.conditions[k].value for k in "BMLX"]))
            r["observed"] = pool


def coverage(metrics):
    if any(x["JRA"] for x in metrics):
        return "pair"
    obj = any(x["CA"] for x in metrics)
    mechanism = any(x["FA"] for x in metrics)
    if obj and mechanism:
        return "split"
    if obj:
        return "object_only"
    return "cause_only" if mechanism else "neither"


def score(root, frozen):
    sys.path.insert(0, str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    summary = defaultdict(Counter)
    cases = defaultdict(set)
    for group, rows in json.loads(frozen).items():
        for r in rows:
            case = tuple(r["case"])
            binding = verify(root/r["path"], case)
            if binding == "query_mismatch":
                summary[group]["mismatch"] += 1
                continue
            label = load_ground_truth(REPO/"process-label/boutique"/case[0], case[1])
            assert label["fault_object"] and label["root_cause"]

            def correct(draft):
                return int(prediction_scores(draft, label)["JRA"])

            draft = r["draft"]
            hit = correct(draft)
            lead = "right" if hit else "wrong"
            counts = Counter(n=1)
            counts[binding] += 1
            counts[lead] += 1
            if not hit:
                counts["wrong_recoverable_in_list"] += any(correct([x]) for x in draft[1:])
            slices = [group]
            if group == "historical":
                pool = r["observed"]
                draft_shape = coverage([prediction_scores([x], label) for x in draft])
                pool_shape = coverage([prediction_scores([x], label) for x in pool])
                eligible = [x for x in pool if x["flags"][:3] == ["supported"] * 3
                            and x["flags"][3] not in ("refuted", "conflict")]
                detail = Counter(rows=1, pool=len(pool), eligible=len(eligible))
                detail["draft_"+draft_shape] += 1
                detail["pool_"+pool_shape] += 1
                detail["observable_pair"] += any(correct([x]) for x in eligible)
                detail["other_eligible"] += sum(not correct([x]) for x in eligible)
                for entry in pool:
                    if correct([entry]):
                        detail["truth_flags_"+"".join(v[0] for v in entry["flags"])] += 1
                for key in ("coverage_"+lead, "coverage_"+lead+"_"+draft_shape):
                    summary[key].update(detail)
                    cases[key].add(case)
                counts["tokens"] += r["tokens"]
                counts["calls"] += len(r["review_ids"])
                counts[lead+"_"+r["verdict"]] += 1
                if r["rank"] is not None:
                    after = correct([draft[r["rank"]]])
                    counts["selection_"+str(hit)+str(after)] += 1
                    counts["selection_tokens"] += r["tokens"]
                if r["kind"] == "embedded":
                    counts.update({k:r[k] for k in ("later_tokens","later_calls","later_tools")})
                    if r["final"]:
                        after = correct(r["final"])
                        counts["final_"+str(hit)+str(after)] += 1
                        if after and not hit:
                            target = identity(r["final"][0])
                            counts["corrected_new_pair"] += target not in list(map(identity,draft))
                            counts["corrected_as_suggested"] += (r["rank"] is not None and
                                                               target == identity(draft[r["rank"]]))
                            counts["correction_tools"] += r["later_tools"]
                            counts["correction_calls"] += r["later_calls"]
                    else:
                        counts[lead+"_no_final"] += 1
                if not hit:
                    slices.append("wrong_in_list" if counts["wrong_recoverable_in_list"] else "wrong_absent")
                slices += [r["kind"], "family_"+case[0], "verdict_"+r["verdict"], "link_"+binding]
            for key in slices:
                summary[key].update(counts)
                cases[key].add(case)
    for key in sorted(summary):
        print("PAIR", key, len(cases[key]), json.dumps(summary[key], sort_keys=True))


def main():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        restore(root, include=lambda p:p.name in {
            "model.jsonl", "trace.json", "result.json", "plan.json",
            "reviews.json", "submission_reviews.json", "review.jsonl"})
        rows = collect(root)
        assert len({r["draft_id"] for r in rows}) == len(rows)
        current = panel(root)
        base = json.dumps(dict(historical=rows, panel=current), sort_keys=True).encode()
        assert sha256(base).hexdigest() == "ef8c9e190faec5b8a63c7f0bd030b2af9038223f551edf0bc42c73fd2270d120"
        observed_sets(root, rows)
        frozen = json.dumps(dict(historical=rows, panel=current), sort_keys=True).encode()
        print("PAIR frozen", sha256(frozen).hexdigest(), flush=True)
        score(root, frozen)


if __name__ == "__main__":
    main()
