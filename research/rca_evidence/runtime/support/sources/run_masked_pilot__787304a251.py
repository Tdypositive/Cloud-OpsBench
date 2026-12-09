"""Cold-start Qwen against the exact proof masks previously used in the fixed-review replay."""

from argparse import ArgumentParser
from copy import deepcopy
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
BASE = HERE.parent / "v3.1调度判断端到端预实验"
sys.path.insert(0, str(BASE))

import audit_scheduler_pilot as audit
import run_scheduler_pilot as pilot
from run_pairs import client, load, require, save, sha


BASE_RESULTS = pilot.OUT
OUT = HERE / "results" / "masked-scheduler-live-20261207"


def proof_mask(case, complete):
    bundle = deepcopy(complete)
    for key, tool in (("cluster", "GetClusterConfiguration"), ("probe", "GetProbeScheduling")):
        action = pilot.core.StepRecord(1, "", "", action_type="tool", action_name=tool, action_input={},
                                       observation=json.dumps(bundle[key]))
        bundle[key] = json.loads(audit.masked_observation(case, action).observation)
    require(bundle["runtime"] == complete["runtime"] and bundle["lease"] == complete["lease"], "Mask changed other observations")
    return bundle


def frozen_inputs():
    base_plan = load(BASE_RESULTS / "plan.json")
    complete = {case: pilot.lab.prepare_case(case) for case in pilot.CASES}
    require(complete == load(BASE_RESULTS / "tool_views.json") and base_plan["files"] == pilot.hashes(complete)
            and base_plan["model"] == pilot.kernel.common.SETTINGS, "Complete evidence inputs changed")
    files = (Path(__file__), HERE / "预实验协议.md", Path(audit.__file__), BASE_RESULTS / "plan.json",
             BASE_RESULTS / "tool_views.json", BASE_RESULTS / "evidence_removal_replay.json", BASE_RESULTS / "summary.json")
    digests = base_plan["files"] | {str(path): sha(path.read_bytes()) for path in files}
    return base_plan, {case: proof_mask(case, bundle) for case, bundle in complete.items()}, digests


def prepare():
    base, masked, digests = frozen_inputs()
    OUT.mkdir(parents=True, exist_ok=False)
    save(OUT / "plan.json", {"cases": base["cases"], "model": base["model"], "settings": base["settings"], "files": digests,
                            "proposal": "v3.1", "reference": str(BASE_RESULTS), "evidence_masks_only": True})
    save(OUT / "tool_views.json", masked)
    print(json.dumps({"cases": base["cases"], "settings": base["settings"]}), flush=True)


def online():
    frozen = load(OUT / "plan.json")
    base, masked, digests = frozen_inputs()
    require(frozen["files"] == digests and frozen["model"] == base["model"] and frozen["settings"] == base["settings"]
            and frozen["cases"] == base["cases"] and masked == load(OUT / "tool_views.json"), "Masked inputs changed")
    rules = pilot.runtime.component.load_rules()
    # Reuse the original dispatcher, while isolating these new live outputs from the historical run directory.
    pilot.OUT = OUT
    with client() as sdk:
        for case in frozen["cases"]:
            result = pilot.dispatch(case, masked[case], pilot.r.Settings(**frozen["settings"]), sdk, rules)
            print(json.dumps({"case": case, "status": result["status"], "tools": result["tools"],
                              "models": result["model_calls"]}), flush=True)


def review_row(event):
    lead = event["lead_candidate"]["root_cause"]
    reviewed = event.get("reviewed_candidate", {})
    scope = event.get("scope_finding", {})
    supported_same_conclusion = (event.get("verdict") == "supported" and reviewed.get("id") == event["lead_candidate"]["id"]
                                 and lead in (pilot.FAULT, pilot.AVAILABLE))
    return {"lead": lead, "review_verdict": event.get("verdict"), "reviewed_cause": reviewed.get("root_cause"),
            "scope": scope.get("status"), "scope_reason": scope.get("reason"), "evidence_refs": scope.get("refs", []),
            "decision": event["decision"], "supported_same_substantive_claim": supported_same_conclusion,
            "scope_blocked_supported_substantive_claim": supported_same_conclusion and scope.get("status") != "supported"
                                                         and event["decision"] != "accept"}


def score():
    frozen = load(OUT / "plan.json")
    base, masked, digests = frozen_inputs()
    require(frozen["files"] == digests and frozen["settings"] == base["settings"]
            and masked == load(OUT / "tool_views.json"), "Inputs changed before scoring")
    complete = load(BASE_RESULTS / "summary.json")
    comparisons = {}
    for case in frozen["cases"]:
        case_dir = OUT / case
        result = load(case_dir / "result.json")
        reviews = [review_row(x) for x in load(case_dir / "reviews.json")]
        queries = load(case_dir / "queries.json")
        ledger = load(case_dir / "ledger.json")
        responses = [json.loads(line) for line in (case_dir / "model.jsonl").read_text(encoding="utf-8").splitlines()]
        require(len(queries) == result["tools"] and len(responses) == result["model_calls"]
                and all(any(query["observation_sha256"] == row["observation_sha256"] and query["tool"] == row["tool"]
                            for row in ledger) for query in queries), "Live tool or model accounting is inconsistent")
        require(result["settings"] == frozen["settings"] and all(x["status"] == "received" for x in responses),
                "A run used different settings or encountered a model transport failure")
        comparisons[case] = {"complete_reference": complete[case]["result"], "masked_live": result,
                             "first_draft": reviews[0]["lead"] if reviews else None,
                             "reviews": reviews, "substantive_submission_on_masked_evidence": bool(result["predictions"])}
    save(OUT / "summary.json", comparisons)
    print(json.dumps({case: {"state": row["masked_live"]["status"], "first_draft": row["first_draft"],
                            "reviews": row["reviews"], "tools": row["masked_live"]["tools"],
                            "models": row["masked_live"]["model_calls"]} for case, row in comparisons.items()}, ensure_ascii=False))


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "online", "score"))
    {"prepare": prepare, "online": online, "score": score}[parser.parse_args().phase]()
