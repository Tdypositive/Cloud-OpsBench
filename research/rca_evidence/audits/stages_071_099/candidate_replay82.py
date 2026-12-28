"""Exposed first drafts, optional scripted snapshots, no live client or answer generation."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout, nullcontext
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import candidate_context82 as context
import cdea_gap_guidance as guidance
from gap_guidance80 import run
from gap_history81 import candidates
from object_trajectory import stage, read, need, REPO, engine, journal
from shared_output_protocol import REMINDER


def reverse_order(packet):
    if not packet or not packet.get("candidates"):
        return packet
    return dict(packet, candidates=list(reversed(packet["candidates"])))


def replay(case, answers, output):
    original = guidance.advance
    views, pool = [], []

    def inject(acq, history):
        block = original(acq, history)
        if not history:
            return block
        ledger = acq.ledger
        view = context.advance(ledger, history, acq.records[-1], views)
        pool.append(candidates(ledger))
        return block + view

    with patch.object(guidance, "advance", inject):
        trace, advice = run(case, answers, output)
    ledger = read(output/"ledger.json")
    observed = {e["step"] for e in ledger if e["status"] == "observed" and not e["error"]}
    steps = trace["steps"]
    need(len(views) == len(steps)-1 and context.MARKER not in steps[0]["prompt"], "Request drift")
    for i, (view, row) in enumerate(zip(views, advice, strict=True), 1):
        msg = steps[i]["prompt"]
        packet = view["packet"]
        need(view["request"] == row["request"] == i+1
             and msg.count(context.MARKER) == int(bool(packet))
             and msg.endswith(guidance.render(row["packet"]) + context.render(packet) + REMINDER),
             "Context delivery mismatch")
        if packet:
            refs = set(packet["refs"])
            need(refs and refs <= observed and max(refs) <= i, "Invalid provenance")
            if view["reason"] == "carry":
                need(i > 1 and views[i-2]["packet"] == packet and views[i-2]["reason"] != "carry"
                     and steps[i-1]["action_name"] == "SelectSymptom", "Stale carry")
            else:
                need(i in refs, "No fresh source")
    if any(x["packet"] for x in views):
        # Control uses the original phase 80 script and the very same response sequence.
        control, unchanged = run(case, answers, output.with_name(output.name + "-control"))
        need(unchanged == advice, "Projection changed acquisition decisions")
        for i, (old, new) in enumerate(zip(control["steps"], steps, strict=True)):
            extra = context.render(views[i-1]["packet"]) if i else ""
            need(old["prompt"][:-len(REMINDER)] + extra + REMINDER == new["prompt"]
                 and signature(old) == signature(new)
                 and old["raw_model_output"] == new["raw_model_output"], "Unexpected intervention")
    if any((x["packet"] or {}).get("candidates") for x in views):
        # Presentation counterbalance only. No candidate score, draft or label is consulted.
        mirrored = []
        def inject_reverse(acq, history):
            block = original(acq, history)
            if not history:
                return block
            return block + context.advance(acq.ledger, history, acq.records[-1], mirrored)

        render = context.render
        with patch.object(context, "render", lambda packet: render(reverse_order(packet))), \
                patch.object(guidance, "advance", inject_reverse):
            other, decisions = run(case, answers, output.with_name(output.name + "-reverse"))
        need(mirrored == views and decisions == advice, "Reordering changed the underlying evidence")
        for i, (old, new) in enumerate(zip(steps, other["steps"], strict=True)):
            packet = views[i-1]["packet"] if i else None
            suffix = render(packet) + REMINDER
            need(old["prompt"].endswith(suffix)
                 and new["prompt"] == old["prompt"][:-len(suffix)] + render(reverse_order(packet)) + REMINDER
                 and signature(old) == signature(new) and old["raw_model_output"] == new["raw_model_output"],
                 "Order control changed more than candidate presentation")
    return steps, advice, views, pool[-1] if pool else []


def signature(step):
    return tuple(step.get(k) for k in ("step_id", "action_type", "action_name", "action_input",
                                       "observation", "error"))


def first_submit(rec, parser):
    """Earlier review hooks could rename a native Submit to ReviewSubmission."""
    path, case, n, draft, source, binding = rec
    steps = read(path)["steps"][:n]
    calls = journal(path.with_name("model.jsonl"))[:n]
    need(all(step["raw_model_output"] == call["text"] for step, call in zip(steps, calls, strict=True)),
         "Archive response mismatch")
    for i, step in enumerate(steps, 1):
        action = parser.parse(step["raw_model_output"])
        if (action["type"] == "tool" and action["action_name"] == "Submit"
                and not parser.validate_submit_payload(action["action_input"])):
            parsed = action["action_input"]["top_3_predictions"]
            if i == n:
                need(parsed == draft, "Submission payload mismatch")
            return (path, case, i, parsed, source, binding), calls[i-1]["response_id"]
    raise ValueError("No valid native draft")


def inspect(rec, path):
    source, key, n, _, _, _ = rec
    case = "boutique/" + "/".join(key)
    archived = read(source)["steps"][:n]
    answers = [s["raw_model_output"] for s in archived]
    steps, advice, views, pool = replay(case, answers, path/"fixed")
    exact = all(signature(a) == signature(b) for a, b in zip(steps[:-1], archived[:-1], strict=True))
    need(steps[-1]["action_type"] == "submit" and not steps[-1]["error"]
         and steps[-1]["action_input"]["top_3_predictions"] == rec[3], "First draft did not parse")
    diff = sorted({k for a,b in zip(steps[:-1],archived[:-1],strict=True)
                   for k in ("step_id","action_type","action_name","action_input","observation","error")
                   if a.get(k) != b.get(k)})
    drift = Counter()
    for before, after in zip(archived[:-1], steps[:-1], strict=True):
        if signature(before) != signature(after):
            kind = "reuse_to_read" if before.get("action_name") == "ReuseObservation" and after["action_type"] == "tool" else "other"
            if all(before.get(k) == after.get(k) for k in ("action_type","action_name","action_input","error")):
                kind = "receipt_only"
            drift[kind] += 1
    result = dict(drift=drift, requests=len(steps), tools=sum(s["action_type"] == "tool" for s in steps),
                  exact=exact, diff=diff, views=views, pool=pool, probes=[])
    terminal = views[-1]["packet"] if views else None
    if not terminal or terminal["kind"] != "binding_question":
        return result
    for depth in (1, 2):
        packet = advice[-1]["packet"]
        if not packet or "check" not in packet:
            break
        check = packet["check"]
        label = check["tool"]
        args = json.dumps(check["arguments"], sort_keys=True)
        answers.insert(-1, f"Thought: Inspect the proposed observation.\nAction: {label}\nAction Input: {args}")
        before = steps
        steps, advice, views, pool = replay(case, answers, path/str(depth))
        need(all(signature(a) == signature(b) and a["prompt"] == b["prompt"]
                 for a, b in zip(before[:-1], steps[:-2], strict=True))
             and before[-1]["prompt"] == steps[-2]["prompt"]
             and steps[-2]["action_type"] == "tool" and steps[-2]["action_name"] == label
             and steps[-2]["action_input"] == check["arguments"], "Scripted prefix mismatch")
        result["probes"].append(dict(view=views[-1], requests=len(steps), pool=pool, mirrored=any((v["packet"] or {}).get("candidates") for v in views),
                                     error=bool(steps[-2].get("error"))))
    return result


def analyze(records, results):
    sys.path.insert(0, str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    groups, cases = defaultdict(Counter), defaultdict(set)
    counts = Counter()
    for rec, item in zip(records, results, strict=True):
        _, key, _, draft, _, _ = rec
        gt = load_ground_truth(REPO/"process-label/boutique"/key[0], key[1])

        def correct(p):
            return bool(prediction_scores([p], gt)["JRA"])

        hit = correct(draft[0])
        missed = not any(map(correct, draft[:3]))
        reason = "right" if hit else "mechanism_error" if prediction_scores(draft,gt)["CA"] else "object_error"
        counts.update(traces=1, requests=item["requests"], tools=item["tools"], aligned=int(item["exact"]))
        counts.update("changed_" + k for k in item["diff"])
        views = item["views"]
        counts.update("drift_steps_" + k for k in item["drift"].elements())
        counts.update("drift_traces_" + k for k in item["drift"])
        counts.update(x["reason"] for x in views)
        counts["scripted_tools"] += len(item["probes"])
        packets = [x["packet"] for x in views if x["packet"]]
        counts["added_prompt_bytes"] += sum(len(context.render(p).encode()) for p in packets)
        counts["reverse_runs"] += int(any(p.get("candidates") for p in packets))
        counts["reverse_runs"] += sum(x["mirrored"] for x in item["probes"])
        if packets:
            counts["control_runs"] += 1 + len(item["probes"])
            counts["control_positions"] += item["requests"] + sum(x["requests"] for x in item["probes"])
        terminal = views[-1]["packet"] if views else None
        stages = [("fixed", terminal, item["pool"])]
        for label, step in zip(("after_owner","after_next"), item["probes"]):
            counts["scripted_errors"] += int(step["error"])
            stages.append((label, step["view"]["packet"], step["pool"]))
        for stage_name, view, pool in stages:
            shown = (view or {}).get("candidates", [])
            pairs = [dict(root_cause=x["mechanism"], fault_object=x["target"]) for x in shown]
            correct_pair = any(map(correct, pairs))
            wrong_pair = any(not correct(p) for p in pairs)
            matched = [row for row in pool if correct(row[0])]
            usable = { (row[0]["root_cause"], row[0]["fault_object"]) for row in pool if row[1] }
            need(all((p["root_cause"],p["fault_object"]) in usable for p in pairs), "Unsupported pair")
            fields = dict(traces=1,
                          fixed_lead_still_displayed=int(any(p["root_cause"] == draft[0]["root_cause"]
                                                       and p["fault_object"] == draft[0]["fault_object"] for p in pairs)),
                          displayed_first_correct=int(bool(pairs) and correct(pairs[0])),
                          displayed_last_correct=int(bool(pairs) and correct(pairs[-1])),
                          node_disabled=int((view or {}).get("history",{}).get("direction") == "toward_disabled"),
                          prefix_aligned=int(item["exact"]), lead_correct=int(hit),
                          absent_from_top3=int(missed), in_observed_pool=int(bool(matched)),
                          supported_BM=int(any(x[1] for x in matched)), supported_BML=int(any(x[2] for x in matched)),
                          supported_BMLX=int(any(x[3] for x in matched)), displayed_pairs=len(pairs),
                          correct_pair_displayed=int(correct_pair), omitted_pair_supplied=int(missed and correct_pair),
                          wrong_pair_displayed=int(wrong_pair), nonempty=int(bool(view)),
                          direction_known=int((view or {}).get("history",{}).get("direction")
                                              in ("toward_disabled","toward_enabled")))
            labels = [stage_name, stage_name+"_"+reason]
            if stage_name == "fixed":
                labels += ["terminal_"+(view["kind"] if view else "silent")]
                labels += ["matched_prefix" if item["exact"] else "changed_prefix"]
            for group in labels:
                groups[group].update(fields)
                cases[group].add(key)
    return dict(counts=dict(counts), groups={k:dict(v,cases=len(cases[k])) for k,v in sorted(groups.items())})


def main():
    need(__debug__, "Replay requires assertions")
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        root = Path(tmp)
        _, records = stage(root/"history")
        need(len(records) == 139 and len({r[1] for r in records}) == 96, "Historical panel drift")
        results = []
        # Restore immutable adapter code once. Each call creates a fresh harness, ledger and SDK.
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root: nullcontext(rt)):
            from runtime.core import OutputParser
            parsed = [first_submit(rec, OutputParser()) for rec in records]
            need(len({rid for _,rid in parsed}) == len(records), "Duplicate native response")
            corrected = [row for row, rid in parsed]
            for i, rec in enumerate(corrected):
                results.append(inspect(rec, root/str(i)))
                if i % 10 == 0:
                    print("Replayed", i+1, file=sys.stderr, flush=True)
        report = analyze(corrected, results)
        from evaluation import load_ground_truth, prediction_scores
        shifts = []
        for old, new in zip(records, corrected, strict=True):
            if old[2] != new[2]:
                cat, name = old[1]
                label = load_ground_truth(REPO/"process-label/boutique"/cat, name)
                shifts.append(dict(case=cat+"/"+name, previous_step=old[2], native_step=new[2],
                                   old_JRA=prediction_scores(old[3],label)["JRA"],
                                   native_JRA=prediction_scores(new[3],label)["JRA"]))
        report["first_submit_shifts"] = shifts
        if shifts:
            import gap_history81
            previous = read(REPO/"research/rca_evidence/experiments/results/GAP_GUIDANCE_NATIVE.json")["history"]
            comparison = gap_history81.summarize(corrected, gap_history81.inspect(corrected))
            report["same_phase81_historical_aggregates"] = comparison == previous
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
