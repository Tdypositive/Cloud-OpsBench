"""Compare earlier named account rejection against newer scoped local quota denial; preserve the foreign-controller negative observation control. Offline only."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from route_cdea_paired_preflight import ARMS, SETTINGS, smoke
from native_main_experiment import ROOT, envelope, make_plan, verify_plan
from paired_cdea_development import install_denials
from run_development import write


OVERNIGHT_CAP = 30_000_000
DEADLINE = "2026-12-14T04:00:00Z"


def main(out):
    install_denials(ROOT)
    frozen_cohort = dict(
        schema=1, purpose="prospective_observable_development_only",
        cases=["boutique/admission/12","boutique/admission/41"],
        target_class="scoped_creation_timing_and_foreign_controller_control",
        prior_offline_probes=[49176091441,49176242780,49176242766,49176242778],
    )
    out.mkdir(mode=0o700,exist_ok=False)
    write(out/"cohort.json",frozen_cohort)
    digest=sha256((out/"cohort.json").read_bytes()).hexdigest()
    plan=make_plan(ROOT,frozen_cohort["cases"],cohort_digest=digest,
                   model="qwen3.8-flash",temperature=0.0,qwen=False,
                   settings=SETTINGS,seed=20261214,provider_timeout_seconds=300,
                   selected_arms=ARMS,stateful_cdea=True,shared_output_protocol=True)
    verify_plan(ROOT,plan)
    assert envelope(plan)["planned_runs"]==4 and plan["automatic_retries"]==0
    assert not any(x["asrs"] for x in plan["arm_flags"].values())
    write(out/"plan.json",plan)
    with TemporaryDirectory() as tmp:
        proof=smoke(plan,Path(tmp))
    controls=dict(primary="Official Top1 JRA (exact fault object and type)",paired_unit="case",
        readout="For each paired case report win/loss/tie and both classifications, before aggregate; keep missing execution distinct from a wrong diagnosis; do not replace cases.",
        process=["Separate native workload selection from observed active-controller proof; preserve cases without same-scope old account rejection.",
                 "Evaluate independently verified exact same ReplicaSet age intervals, positive configured account identity at capture, strict displayed quota table/details cross-check and full source references.",
                 "Record whether each observation and condition was delivered, how many old/current mechanisms were cited, and final ranking separately.",
                 "Do not substitute missing/foreign/overlapping event or empty inventory for local mechanism; do not claim attempt-level precedence or X.",
                 "Keep exact top-1 official scoring distinct from complete per-case diagnostic trace; keep receipts and scope/no request-level inference.",
                 "Compare paid tokens and tool counts only after execution, no retry and no resource state influences acquisition; all arms through shared cap and verified cutoff."],
        inference="Observable-development positive and negative selected before labels; exclusive original and CDEA arms, no ASRS, no confirmatory population effect.",
        shared_night_token_cap=OVERNIGHT_CAP,cutoff_utc=DEADLINE,live_launcher_installed=False)
    write(out/"analysis-controls.json",controls)
    report=dict(provider_calls=0,official_scores_computed=0,labels_read=0,paid_launch_enabled=False,
                algorithm_revision=plan["code_revision"],plan_id=plan["plan_id"],
                two_cases=frozen_cohort["cases"],target_class=frozen_cohort["target_class"],
                synthetic_workers=proof,safe_envelope=envelope(plan),shared_night_token_cap=OVERNIGHT_CAP,cutoff_utc=DEADLINE)
    write(out/"offline-verification.json",report)
    print("NIGHT_PREFLIGHT "+json.dumps(report),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    main(parser.parse_args().out.resolve())
