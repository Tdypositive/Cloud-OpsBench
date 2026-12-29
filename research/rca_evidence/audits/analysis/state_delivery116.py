"""Offline only. Trace the evidence boundary without modifying prompts or scoring replies."""
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from functools import partial
from io import StringIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch

import block_models88  # noqa: F401
import tiktoken
import fixed107 as fixed
from replay100 import summary
from replay_priority105 import REPO, fixture, stage, engine, need, sha, encode
from replay98 import PlacementLedger

BASE = REPO / "research/rca_evidence"
RESULTS = BASE / "experiments/results"
ARMS = ("v3", "summary", "direct")


def fields(raw):
    """Read literal lines independently. No inference from missing/truncated fields."""
    def unique(key):
        values = re.findall(r"^" + re.escape(key) + r":[ \t]*([^\n]*)", raw, re.M)
        return values[0].strip() if len(values) == 1 else ""
    return unique


def landmarks(entries, raw_by_ref, state):
    out = Counter()
    for entry in entries:
        if entry["status"] != "observed":
            continue
        i, args = entry["step"], entry["args"]
        facts = entry["facts"]
        raw = raw_by_ref[i]
        if not isinstance(raw, str):
            continue
        out["observed"] += 1
        if any(v is not None for v in facts.values()):
            out["typed_entry"] += 1
            out["copied_to_F"] += any(f.get("ref") == i and f.get("fields") == facts for f in state["F"])
        if entry["tool"] != "DescribeResource" or args.get("resource_type") not in ("pod", "pods"):
            continue
        read = fields(raw)
        if not read("Name") or not read("Namespace") or (read("Name"), read("Namespace")) != (
                args.get("name"), args.get("namespace")):
            continue
        out["pod"] += 1
        pod = facts.get("pod", {})
        for name, key in (("Status", "status"), ("Controlled By", "owner")):
            value = read(name)
            if not value or value.lower() == "<none>":
                continue
            out[key] += 1
            out[key+"_match"] += pod.get(key) == value
            if key == "owner":
                out["owner_R"] += any(r.get("kind") == "displayed_owner" and r.get("owner") == value
                                      and i in r["refs"] for r in state["R"])
        if re.search(r"(?m)^[ \t]*Warning[ \t]+FailedScheduling[ \t]", raw):
            out["schedule_warning"] += 1
            out["parsed_restrictions"] += bool(pod.get("scheduler_events"))
        if re.search(r"(?m)^[ \t]*Warning[ \t]+(?!FailedScheduling\b)\w", raw):
            out["other_warning"] += 1
        if read("Node") and read("Node") != "<none>":
            out["assigned"] += 1
            out["node_in_pod_field"] += "node" in pod
    return out


def local_blocks(steps):
    result = []
    for s in steps:
        head, sep, tail = s["prompt"].partition(summary.MARK)
        if sep:
            need(tail.endswith(fixture.REMINDER), "Unexpected summary boundary")
            result.append(json.loads(tail.removesuffix(fixture.REMINDER)))
        else:
            result.append({})
    return result


def summarise(ledger, steps, path, arm):
    from harness.context import ContextBuilder
    state = ledger.state
    entries = ledger.entries
    refs = [e["step"] for e in entries]
    need(refs == state["E"] and len(refs) == len(set(refs)), "Evidence reference mismatch")
    need([a["ref"] for a in state["A"]] == refs, "Unaligned action journal")
    need(set(state["H"]) == set(state["V"]) == set(state["Q"]), "Candidate map drift")
    need(steps[-1]["action_type"] == "submit", "No final submission")
    raw, visible = {}, set()
    counts = Counter(requests=len(steps), native=0, extra=0)
    for e, s in zip(entries, ledger.steps, strict=True):
        i = e["step"]
        need(i == s.step_id and sha(s.observation or "") == e["observation_sha256"], "Receipt drift")
        raw[i] = s.observation
        name = "native" if i > 0 else "extra"
        counts[name] += 1
        if i > 0:
            needle = ContextBuilder._format_step(s)
            def present(prompt):
                return needle in prompt
        else:
            def present(prompt):
                _, marker, suffix = prompt.partition(fixed.MARKER)
                return bool(marker and any(r["ref"] == i and r["observation"] == s.observation
                            and r["tool"] == s.action_name and r["arguments"] == s.action_input
                            for r in json.loads(suffix.removesuffix(fixture.REMINDER))))
        need(abs(i) < len(steps), "No next input")
        counts[name+"_next"] += present(steps[abs(i)]["prompt"])
        if present(steps[-1]["prompt"]):
            visible.add(i)
            counts[name+"_final"] += 1

    packets = {r["request"]: r["packet"] for r in fixture.read(path/"advice.json") if r["packet"]}
    blocks = local_blocks(steps)
    need(arm == "summary" or not any(blocks), "Unrequested delta")
    final = blocks[-1]
    verdicts = [b.get("local_tests", {}) for b in blocks]
    displayed = {k for row in verdicts for k in row}
    last = set(verdicts[-1])
    counts.update(packet_requests=len(packets), packet_at_submit=int(len(steps) in packets),
                  delta_requests=sum(map(bool,blocks)), delta_at_submit=int(bool(final)),
                  prior_delta_only=int(any(blocks[:-1]) and not final),
                  verdict_requests=sum(map(bool, verdicts)), verdict_at_submit=int(bool(last)),
                  verdict_ever=int(bool(displayed)), pending_C=int(state["C"].get("mode")=="pending_reassessment"),
                  has_h=int(bool(state["H"])), has_g=int(bool(state["G"])),
                  has_R=int(bool(state["R"])), has_F=int(bool(state["F"])),
                  has_decided=int(any(v != "unknown" for axes in state["V"].values() for v in axes.values())),
                  has_candidate_set=int(bool(state["candidate_sets"].get("sets"))),
                  has_comparison=int(bool(state["local_candidate_comparisons"])),
                  tracked_gap=int(bool(ledger.gap_history.snapshot())),
                  actionable=int(any(x["status"]=="actionable" for x in ledger.gap_history.snapshot())),
                  final_after_internal=int(len(steps)>1 and steps[-2]["action_type"]=="internal"),
                  final_after_tool=int(len(steps)>1 and steps[-2]["action_type"]=="tool"),
                  candidates=len(state["H"]), gaps=len(state["G"]),
                  projected_final=len(last & set(state["H"])))
    counts.update(landmarks(entries, raw, state))
    counts.update("type_"+b["update"] for b in blocks if b)
    # No prompt, entity name, tool argument or model reply in the exported report.
    proof = {}
    for key, axes in state["V"].items():
        if not all(axes[a] == "supported" for a in "BM"):
            continue
        sources = [set(state["Q"][key]["conditions"][a].get("positive", [])) for a in "BM"]
        proof[key] = dict(visible=all(bool(r) and r <= visible for r in sources),
                          extra=any(i < 0 for r in sources for i in r),
                          shown=key in displayed, final=key in last,
                          link=axes["L"] == "supported", excluded=axes["X"] == "supported")
    return counts, proof, summary.fingerprint(state)


def collect(rec, reference, folder, tok):
    # Only the harness sees the scripted model output. No labels in the hooks.
    holders = []
    append = PlacementLedger.append

    def watch(self, step):
        append(self, step)
        if not holders or holders[-1] is not self:
            holders.append(self)

    result = {}
    with patch.object(PlacementLedger, "append", watch):
        info, base = fixed.replay(rec, folder/"v3", False)
        need(rec[-1] == "exact_receipt" and not info["drift"] and
             not any(s.get("error") for s in fixed.trajectory(base)), "Strict replay drift")
        result["v3"] = summarise(holders[-1], base, folder/"v3", "v3")
        with patch.object(fixture, "execute", partial(fixture.execute, state_summary=True)):
            other, trial = fixed.replay(rec, folder/"summary", False)
        need(info == other, "Summary altered execution")
        for a,b,r in zip(base, trial, reference["rows"], strict=True):
            need(sha(a["prompt"]) == r["a"] and sha(b["prompt"]) == r["b"], "Phase 100 drift")
            need(fixture.signature(a) == fixture.signature(b), "Native history changed")
        result["summary"] = summarise(holders[-1], trial, folder/"summary", "summary")
        need(result["summary"][2] == result["v3"][2], "Summary mutated state")
        direct, _ = fixed.scripted(rec, base, folder/"direct", "direct")
        obs = fixture.read(folder/"direct"/"observations.json")
        fixed.check_delivery(base, direct, obs, tok)
        result["direct"] = summarise(holders[-1], direct, folder/"direct", "direct")
    need(len(holders)==3, "Ledger scope changed")
    return result


def grade(rec, reference, data, control):
    from evaluation import load_ground_truth, prediction_scores
    label = load_ground_truth(REPO/"process-label/boutique"/rec[1][0],rec[1][1])

    def correct(name):
        cause, sep, obj = name.partition("@")
        return bool(sep and prediction_scores([dict(root_cause=cause,fault_object=obj)], label)["JRA"])

    row = dict(trace=reference["trace"], group=reference["group"], draft=reference["correct"])
    for arm, (counts, proofs, _) in data.items():
        good = [r for k,r in proofs.items() if correct(k)]
        counts.update(joint=int(bool(proofs)), labelled_joint=int(bool(good)),
                      other_joint=int(any(not correct(k) for k in proofs)),
                      joint_competes=int(bool(good) and len(good)<len(proofs)))
        for k in ("visible","extra","shown","final","link","excluded"):
            counts["labelled_"+k] = int(any(r[k] for r in good))
        row[arm] = dict(counts)
    row["gain"] = bool(row["direct"]["labelled_joint"] and not row["v3"]["labelled_joint"])
    need(row["gain"] == bool(control["direct"]["gain"]) and row["draft"] == control["draft_correct"],
         "Phase 107 mismatch")
    return row


def main():
    references = fixture.read(RESULTS/"STATE_GUIDANCE.json")["traces"]
    tok = tiktoken.get_encoding("cl100k_base")
    with TemporaryDirectory() as td, redirect_stdout(StringIO()):
        root = Path(td)
        _, records = stage(root)
        pairs = [(rec,r) for rec,r in zip(records,references,strict=True) if r["exact"]]
        with engine(REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            data = [collect(rec, r, root/str(r["trace"]), tok) for rec,r in pairs]
        seal = sha(encode(data))
        controls = {r["trace"]:r for r in fixture.read(RESULTS/"FIXED107.json")["rows"]}
        rows = [grade(rec,r,d,controls[r["trace"]]) for (rec,r),d in zip(pairs,data,strict=True)]
        need(len(rows)==136 and len({r["group"] for r in rows})==95, "Sample drift")
        groups = {}
        for name, selected in (("all",rows), ("wrong",[r for r in rows if not r["draft"]]),
                               ("gained_wrong",[r for r in rows if not r["draft"] and r["gain"]])):
            totals = {arm:dict(sum((Counter(r[arm]) for r in selected), Counter())) for arm in ARMS}
            groups[name] = dict(n=len(selected),cases=len({r["group"] for r in selected}),arms=totals)
        need(len(pairs)==136 and groups["wrong"]["n"]==24 and groups["gained_wrong"]["n"]==11
             and sum(r["gain"] for r in rows)==49, "Changed partitions")
        need(groups["all"]["arms"]["summary"]["delta_requests"]==117, "Summary drift")
    print(encode(dict(seal=seal,groups=groups,rows=rows)))


if __name__ == "__main__":
    main()
