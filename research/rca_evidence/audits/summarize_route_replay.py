"""Post-replay metrics. Scoring only occurs after both arms have been frozen."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "agents/cloudops_skill_agent"))
from evaluation import load_ground_truth, prediction_scores


def summarize(rows):
    families = Counter()
    cases = set()
    totals = Counter()
    for row in rows:
        case = row["case"]
        family, number = case.split("/")
        assert case not in cases
        cases.add(case)
        families[family] += 1
        prior, after = row["control"], row["treatment"]
        assert len(prior["frames"]) == len(after["frames"])
        totals["all_prefixes"] += len(after["frames"])
        if prior == after:
            continue
        totals[family + "_changed"] += 1
        totals["extra_reads"] += len(after["reads"]) - len(prior["reads"])
        totals["extra_observation_chars"] += (sum(r["chars"] for r in after["reads"]) -
                                             sum(r["chars"] for r in prior["reads"]))
        if family != "service":
            continue
        gt = load_ground_truth(ROOT / "process-label/boutique" / family, number)
        for name, arm in (("control", prior), ("treatment", after)):
            final = arm["frames"][-1]
            findings = final["context"]["findings"]
            totals[name + "_bound"] += any(v["B"] == "supported" for v in arm["verdicts"].values())
            totals[name + "_mechanism"] += bool(findings)
            totals[name + "_multiple"] += len(findings) > 1
            totals[name + "_linked"] += any(f["local_link"] for f in findings.values())
            totals[name + "_gate_eligible"] += "accept" in arm["gate_probes"].values()
            if len(findings) == 1:
                identity, = findings
                cause, obj = identity.split("@", 1)
                score = prediction_scores([dict(root_cause=cause, fault_object=obj)], gt)
                totals[name + "_single_candidate_match"] += int(score["JRA"])
                totals[name + "_visible"] += identity in final["visible_candidates"]
                if not findings[identity]["local_link"]:
                    totals[name + "_unlinked_gate_accept"] += arm["gate_probes"][identity] == "accept"
                    totals[name + "_" + str(findings[identity]["limitation"])] += 1
    return dict(families=dict(families), changed_cases_only=dict(totals))


if __name__ == "__main__":
    raw = Path(sys.argv[1]).read_bytes()
    print("FROZEN_PAIRS", sha256(raw).hexdigest(), flush=True)
    result = summarize([json.loads(line) for line in raw.splitlines()])
    print("MATCHED_REPLAY", json.dumps(result, sort_keys=True), flush=True)
    assert result["families"] == dict(service=54, runtime=45, scheduling=164, performance=29)
