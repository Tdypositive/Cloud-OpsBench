"""Phase 62. Constructibility audit only. Never read model answers or scoring labels."""
from collections import Counter, defaultdict
import csv
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters import REPO, engine
from blind_contrast import rebuild
from blind_design import line_view
from blind_event_attribution import event_roles
from blind_event_evidence import Evidence, check, receipt
from blind_event_preview import views
from blind_event_mechanisms import unpack
from blind_node_review import digest, dump


def inventory(samples):
    with (Path(__file__).resolve().parents[1]/"exposure_inventory.csv").open() as f:
        records = list(csv.DictReader(f))
    index = {r["id"]: r for r in records}
    check(len(index) == len(records) == 754)
    roles = Counter((r["system"], r["role"]) for r in records)
    check(roles == {("boutique", "development"): 550, ("trainticket", "quarantine"): 204})
    aligned = {k for k, v in index.items() if v["aligned_replays"] != "?"}
    used = {digest("boutique/" + "/".join(s["case"]))[:20] for s in samples}
    check(all(index[k]["role"] == "development" for k in used))
    return dict(development=roles["boutique", "development"], quarantine=roles["trainticket", "quarantine"],
                aligned=len(aligned), in_panel=len(used), panel_aligned=len(used & aligned),
                aligned_outside_panel=len(aligned - used), independent_confirmed=0)


def assess(proof, counts, tests, available):
    """Find a short witness, then corrupt individual fields without changing the view."""
    joint = next(iter(proof.joint), None)
    event = max(proof.events, key=lambda r: len(r["lines"]), default=None)
    answer = dict(choice=None, joint=joint, event=event)
    result = proof.score(dump(answer))
    check(result["choice"] == "abstain" and result["trigger"] == result["symptom_link"] == "unknown")
    counts["views"] += 1
    counts["joint_" + result["joint"]] += 1
    counts["event_" + result["event"]] += 1
    check("unsupported" not in result.values())
    if joint and event:
        cost = len(joint["sources"]) + len(event["lines"])
        for limit in (3, 4, 5):
            counts["joint_with_strongest_at_" + str(limit)] += int(cost <= limit)

    def reject(label, field, claim):
        got = proof.score(dump(dict(answer, **{field: claim})))
        check(got == dict(result, **{field: "unsupported"}))
        tests[label] += 1

    if joint:
        sources = joint["sources"]
        counts["min_sources_" + str(len(sources))] += 1
        for source in sources:
            reject("missing_source", "joint", dict(joint, sources=[k for k in sources if k != source]))
        for source in sources:
            for other in sorted(available - set(sources)):
                trial = dict(joint, sources=[other if s == source else s for s in sources])
                key = proof.score(dump(dict(answer, joint=trial)))["joint"]
                counts["substitution_" + key] += 1
        reject("fabricated_source", "joint", dict(joint, sources=["R?"] + sources[1:]))
        reject("duplicate_source", "joint", dict(joint, sources=sources + sources[:1]))
        reject("singleton", "joint", dict(joint, members=joint["members"][:1]))
    if event:
        reject("different_node", "event", dict(event, node=event["node"] + ".other"))
        reject("wrong_state", "event", dict(event, state={
            "toward_disabled": "toward_enabled", "toward_enabled": "toward_disabled",
            "enabled": "disabled", "disabled": "enabled"}[event["state"]]))
        if len(event["lines"]) == 2:
            reject("swapped_lines", "event", dict(event, lines=event["lines"][::-1]))
            reject("one_line_order", "event", dict(event, lines=event["lines"][1:]))
    return answer


def audit(samples, project):
    counts = defaultdict(Counter)
    cases = defaultdict(set)
    rejected = Counter()
    messages = []
    for s in samples:
        source = unpack(line_view(s["prompts"][-1]))
        check(dict(source, observations=source["observations"][:-1]) == unpack(s["prompts"][-2]))
        reduced, full = views(source, s["status"])
        roles = event_roles(full["observations"][-1], s["status"])
        for name, body in ([("control", full)] if not roles else [("full", full), ("reduced", reduced)]):
            proof = Evidence(body, project)
            cases[name].add(tuple(s["case"]))
            messages.append(digest(proof.prompt))
            witness = assess(proof, counts[name], rejected,
                             set(map(receipt, body['observations'][:-1])))
            order = [e for e in proof.events if len(e["lines"]) == 2]
            if name == "full":
                check(len(order) == 1 and tuple(order[0]["lines"]) == roles
                      and order[0]["state"] == s["status"])
                baseline = witness
                original = proof.joint
                counts[name][s["status"]] += 1
            elif name == "reduced":
                check(not order and proof.joint == original and witness["event"]
                      and witness["event"]["lines"] == [roles[1]])
                check(proof.score(dump(baseline))["event"] == "unsupported")
                rejected["withheld_line"] += 1
            else:
                check(not order and reduced == full)
                if proof.score(dump(dict(witness, event=dict(node=body["observations"][-1]["arguments"]["name"],
                        state="toward_disabled", lines=[]))))["event"] != "unsupported":
                    raise ValueError("Order without event references")
                rejected["empty_order"] += 1
    check(len(set(messages)) == len(messages) == 28)
    for name in counts:
        counts[name]["cases"] = len(cases[name])
    return dict(counts, rejected=rejected, inventory=inventory(samples),
                panel=dict(prefixes=len(samples), views=len(messages), digest=digest(dump(messages)),
                           model_calls=0, total_rejected=sum(rejected.values())))


def main():
    from reconcile_blind import extract
    from blind_review_batch import verified
    with TemporaryDirectory() as tmp:
        extract(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz", Path(tmp))
        samples = json.loads((Path(tmp)/"views.json").read_bytes())
        verified(samples)
    with engine(REPO) as rt:
        rules = rt.component.load_rules()
        result = audit(samples, lambda b: rebuild(b, rt.component, rules))
    for name, counts in result.items():
        print("AUDIT62", name, dump(counts))


if __name__ == "__main__":
    main()
