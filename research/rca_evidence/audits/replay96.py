"""Run on private fixed responses. Emit only counts, step numbers and checked flags."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from branch_ledger import SELECT, need, paths
import cdea_integrated as guidance
from cdea_gap_guidance import render
import native_main_experiment as native
from native_treatment import execute
from node_event_preflight import Fixture
from quiet_native79_score import check_run, unpack
from shared_output_protocol import REMINDER


def play(case, study, answers, address):
    with TemporaryDirectory() as temp, redirect_stdout(StringIO()):
        path = Path(temp) / "trial"
        fixture = Fixture(answers)
        result = execute(native.ROOT, case, path, cdea=True, asrs=False,
                         settings=study["settings"], model=study["model"],
                         temperature=study["temperature"], qwen=False, sdk=fixture,
                         shared_output_protocol=True, evidence_guidance=True, address_guidance=address)
        trace, entries, advice = [native.read(path / (key + ".json"))
                                  for key in ("trace", "ledger", "advice")]
        guidance.verify(trace, entries, advice, address=address)
        need(result["cdea_policy_version"] == (guidance.ADDRESS_POLICY if address else guidance.POLICY)
             and len(trace["steps"]) == fixture.calls == len(answers)
             and not native.read(path / "reviews.json"), "unexpected execution")
        return trace["steps"], {r["request"]: r["packet"] for r in advice if r["packet"]}


def compare(case, arm, study, original):
    answers = [s["raw_model_output"] for s in original]
    old, before = play(case, study, answers, False)
    new, after = play(case, study, answers, True)
    changed = []
    for i, (ref, a, b) in enumerate(zip(original, old, new, strict=True), 1):
        need(all(ref.get(k) == a.get(k) == b.get(k) for k in
                 ("action_type", "action_name", "action_input", "observation", "error", "raw_model_output")),
             "Original action or receipt changed")
        base = a["prompt"].removesuffix(render(before.get(i)) + REMINDER)
        need(base + (render(before.get(i)) if arm == "native_cdea" else "") + REMINDER == ref["prompt"]
             and base + render(after.get(i)) + REMINDER == b["prompt"], "Non-guidance input changed")
        if a["prompt"] != b["prompt"]:
            msg = after.get(i) or {}
            need("template_edge" in msg and not ({"check", "rank", "root_cause", "fault_object"} & msg.keys()),
                 "unrelated guidance change")
            changed.append(dict(request=i, refs=msg["refs"], pod="endpoint_pod_env_port" in msg,
                                chars=len(b["prompt"])-len(a["prompt"]), replaced=i in before))
    return dict(case=case, arm=arm, requests=len(new), tools=sum(s["action_type"] == "tool" for s in new),
                changed=changed)


def main():
    repo = Path(os.environ["GITHUB_WORKSPACE"]) / "report"
    tmp = Path(os.environ["RUNNER_TEMP"])
    work = tmp / "checked96"
    if sys.argv[1] == "authenticate":
        # Run with frozen source, plan and accounting validators.
        work.mkdir(mode=0o700)
        out = unpack(tmp / "native94.tar.gz", work)
        study, seq, data, account = check_run(out, repo / paths(SELECT), os.environ["PLAN94"],
                                              os.environ["RUN94"], phase=94)
        need(len(data) == len(seq) == 8 and account["bound_complete"] == 66, "Incomplete study")
        return
    out = work / "v2-run"
    study = native.read(out / "frozen-native-plan.json")
    rows = []
    for a in study["assignments"]:
        for arm in a["arms"]:
            steps = native.read(native.arm_path(out, a["case"], arm) / "trace.json")["steps"]
            rows.append(compare(a["case"], arm, study, steps))
    need(len(rows) == 8 and sum(r["requests"] for r in rows) == 66, "Incomplete replay")
    print("REPLAY96", json.dumps(rows, separators=(",", ":")))


if __name__ == "__main__":
    main()
