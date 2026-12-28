"""Phase 65 offline freeze. No client, budget registration or model calls."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from adapters import REPO, engine
from archive_review_pairs import identity
from blind_event_binding import matched, reconstruct, restore_inputs
import blind_event_coverage as census
from blind_event_coverage import require
from blind_event_evidence import orders, packet
from blind_event_preview import materialize, views
from blind_event_register import FROZEN
from blind_node_review import digest, dump
from blind_receipt_specificity import ReceiptAudit
from blind_three_arm import case_mean, manifest, schedule, score
from evidence_binding import Source, node_request


def prior_key(body):
    return digest(dump(dict(body, observations=body["observations"][:-1])))


def freeze(root, rt, samples):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    leads = defaultdict(set)
    old = []
    for s in samples:
        text = census.line_view(s["prompts"][-1])
        original = json.loads(text[len(census.INSTRUCTION):])
        leads[prior_key(original)].add(identity(s["lead"]))
        old.append(dict(s, prompts=[text]))
    _, old_bank, summary = materialize(old)
    require(summary["plan"] == FROZEN, "Historical protocol changed")
    capture = census.before_read

    def record(question, observations, draft, target):
        pair = capture(question, observations, draft, target)
        leads[digest(dump(pair[1]))].add(identity(draft[0]))
        return pair

    with patch.object(census, "before_read", record):
        bank, origins, _ = restore_inputs(root, rt, samples)
    rows, matched_manifest, link, keys = [], [], Counter(), []
    rules = rt.component.load_rules()
    for uid, (case, original) in sorted(bank.items()):
        prefix = prior_key(original)
        before = dict(original, observations=original["observations"][:-1])
        hits = [p for p in before["candidates"] if identity(p) in leads[prefix]]
        lead = hits[0] if len(hits) == len(leads[prefix]) == 1 else None
        link["unique" if lead else "uncertain"] += 1
        if "panel" in origins[uid] and "target" in origins[uid]:
            link["overlap_agree" if lead else "overlap_uncertain"] += 1
        registry = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                                                        system="boutique", fault_category=case[0]))

        def build(b):
            return reconstruct(b, rt, rules, registry)

        receipts = ReceiptAudit(before, build)
        _, (scope, tool, args, _) = build(before)
        name = json.loads(args)["name"]
        expected = node_request(before, scope, tool, json.loads(args))
        raw_by_step = {r["step"]: "".join(s["text"] for s in r["spans"]) for r in before["observations"]}
        entries = [dict(step=r["step"], tool=r["tool"], status=r["status"], args=r["arguments"])
                   for r in before["observations"]]
        reason, nodes = census.visible_nodes(SimpleNamespace(entries=entries, raw=raw_by_step.__getitem__))
        require(reason == "available", "Missing node inventory")
        arms, _ = matched(before, uid, registry, expected, name, nodes)
        matched_manifest.append(arms)
        keys.append([case, prefix, lead["id"] if lead else None])
        cache, _ = census.scan(registry)
        candidates = {}
        for node in nodes:
            state, raw = cache[node]
            if state not in census.USABLE:
                continue
            body, token = census.event_body(before, node, raw, state)
            event = body["observations"][-1]
            source = Source.capture(before, scope, event["tool"], event["arguments"], event["step"], raw)
            candidates[token] = (body, source)
            if node == name and state in census.DIRECTIONS:
                reduced, _ = views(body, state)
                candidates[digest(packet(reduced))] = (reduced, source)
        for kind, tokens in arms.items():
            if kind != "target" and not arms.get("masked"):
                continue
            for token in tokens:
                body, source = candidates[token]
                require(prior_key(body) == prefix, "Candidate or pre-read drift")
                rows.append(dict(case=case, prefix=prefix, kind=kind, uid=token, body=body, focus=name,
                                 source=source, expected=expected, audit=receipts, lead=lead))
    prior = json.loads((Path(__file__).resolve().parents[2]/"experiments/results/EVIDENCE_BINDING_RESULTS.json").read_bytes())
    require(digest(dump(matched_manifest)) == prior["primary"]["results"]["manifest"]["sha256"],
            "Phase 64 pairing drift")
    require(len({k[1] for k in keys}) == 22, "Ambiguous target")
    sizes = Counter(r["kind"] for r in rows)
    require(sizes == dict(target=22, masked=13, opposite=15, natural=13), "Unexpected denominators")
    slots = schedule(rows)
    historical = {k for k, _ in old_bank}
    require(historical <= {k for r, a, k, _ in slots if a == "A"}, "Historical A mismatch")
    plan = manifest(slots)
    plan.update(sizes=sizes, linkage=link, linkage_digest=digest(dump(keys)), historical_A=len(historical))
    return rows, slots, plan


def simulate(slots):
    """Exercise actual frozen rows with generated text and a synthetic judge."""
    replies = []
    for row, arm, key, pid in slots:
        body = row["body"]
        if arm != "C":
            reply = dict(choice=None, evidence_ids=[])
        else:
            audit = row["audit"]
            group = sorted(audit.groups)[0]
            refs = min(audit.options[group], key=lambda v: (len(v), sorted(v)))
            claim = max(orders(body["observations"][-1]), key=lambda v: len(v["lines"]), default=None)
            direction = claim["state"] if (claim and len(claim["lines"]) == 2
                                           and row["focus"] == claim["node"]) else None
            reply = dict(choice=None, joint=dict(members=list(group), sources=sorted(refs)),
                         event=claim, target_direction=direction)
        replies.append(dict(prompt_sha256=key, payload_sha256=pid, text=dump(reply)))
    judge = lambda *args: False
    dry = score(slots, replies, judge)
    n = sum(v["compliant"] for v in dry["counts"].values())
    require(n == len(slots), "Synthetic claim failed")
    require(dry["counts"]["target_C"]["direction_verified"] == 13, "Direction drift")
    require(dry["counts"]["opposite_C"]["direction_unknown"] == 15, "Attribution drift")
    # One arbitrary missing result at each of the planned positions.
    for i in range(len(slots)):
        out = score(slots, replies[:i] + replies[i+1:], judge)
        require(sum(v["missing"] for v in out["counts"].values()) == 1, "Lost denominator")
    return dict(constructed=n, single_missing_tests=len(slots))


def headroom(rows, judge):
    stats = {}
    for name, group in (("all", [r for r in rows if r["kind"] == "target"]),
                        ("ordered", [r for r in rows if r["kind"] == "target" and orders(r["body"]["observations"][-1])]),
                        ("empty", [r for r in rows if r["kind"] == "target" and not orders(r["body"]["observations"][-1])])):
        counts = Counter(prefixes=len(group), cases=len({r["case"] for r in group}))
        covered, baseline = [], []
        for r in group:
            hit = any(judge(r["case"], p) for p in r["body"]["candidates"])
            covered.append((r, int(hit)))
            counts["covered"] += hit
            if r["lead"] is None:
                counts["unlinked"] += 1
                continue
            right = judge(r["case"], r["lead"])
            require(not right or hit, "Lead absent from candidate set")
            baseline.append((r, int(right)))
            counts["right" if right else "correctable" if hit else "unreachable"] += 1
        stats[name] = dict(counts, case_lead=case_mean(baseline), case_ceiling=case_mean(covered))
    return stats


def main():
    from reconcile_blind import extract
    from blind_review_batch import verified
    with TemporaryDirectory() as tmp:
        extract(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz", Path(tmp))
        samples = json.loads((Path(tmp)/"views.json").read_bytes())
        verified(samples)
    with TemporaryDirectory() as tmp, engine(REPO) as rt, redirect_stdout(StringIO()):
        rows, slots, plan = freeze(Path(tmp), rt, samples)
    print("AUDIT65 plan", dump(plan), flush=True)
    print("AUDIT65 dry", dump(simulate(slots)), flush=True)
    # Descriptive ceiling only. No input synthesis or reordering after label access.
    sys.path.insert(0, str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    labels = {c: load_ground_truth(REPO/"process-label/boutique"/c[0], c[1]) for c in {r["case"] for r in rows}}
    require(len(labels) == 15 and all(gt.get("fault_object") and gt.get("root_cause")
                                     for gt in labels.values()), "Label alignment")
    summary = headroom(rows, lambda c, p: bool(prediction_scores([p], labels[c])["JRA"]))
    print("AUDIT65 headroom", dump(summary))


if __name__ == "__main__":
    main()
