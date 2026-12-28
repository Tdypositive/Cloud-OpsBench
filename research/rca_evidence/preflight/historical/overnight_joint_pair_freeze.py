"""Isolate the extra action of ASRS after the same online CDEA diagnosis. Offline only."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from route_cdea_paired_preflight import SETTINGS
from overnight_joint_preflight_smoke import smoke

ARMS=("native_cdea","native_cdea_asrs")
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
        target_class="asrs_incremental_capture_qualification",
        prior_offline_probes=[49176242780,49177511650],
    )
    out.mkdir(mode=0o700,exist_ok=False)
    write(out/"cohort.json",frozen_cohort)
    digest=sha256((out/"cohort.json").read_bytes()).hexdigest()
    plan=make_plan(ROOT,frozen_cohort["cases"],cohort_digest=digest,
                   model="qwen3.8-flash",temperature=0.0,qwen=False,
                   settings=SETTINGS,seed=20261214,provider_timeout_seconds=300,
                   selected_arms=ARMS,stateful_cdea=True,shared_output_protocol=True,selective_asrs=True)
    verify_plan(ROOT,plan)
    assert envelope(plan)["planned_runs"]==4 and plan["automatic_retries"]==0
    assert plan["arm_flags"]=={"native_cdea":{"cdea":True,"asrs":False},"native_cdea_asrs":{"cdea":True,"asrs":True}}
    assert plan["selective_asrs"] and SETTINGS["diagnostic_tokens"]==4096 and SETTINGS["review_tokens"]==16384
    write(out/"plan.json",plan)
    with TemporaryDirectory() as tmp:
        proof=smoke(plan,Path(tmp))
    controls=dict(primary="Preservation/completion after a qualified latest local proof: /12 numbered review reached at the actual draft; /41 evidence-qualified direct local acceptance without review.",paired_unit="case",
        secondary="Unmodified official Top1 JRA on completed accepted diagnoses; both R1 paired drafts were already correct, so no incremental JRA promise.",
        readout="For each paired case report win/loss/tie and both classifications, before aggregate; keep missing execution distinct from a wrong diagnosis; do not replace cases.",
        process=["Same selected cases in both arms, CDEA vs CDEA+ASRS; no Original rerun and no result-based substitution.",
                 "Freeze main model temperature 0, 4,096 output ceiling and model-default thinking on both arms. Only the combined arm may request 16,384 structured review.",
                 "Report official rank-1 scoring on completed valid accepted submissions, separate scoped acceptance, evidence-based unresolved results, execution failure and absent submissions. Do not re-label missing or abstained as a wrong accepted diagnosis.",
                 "Compare B/M/L/X, bounded certificate and exact proposed/current differing hypothesis, when same evidence uniquely qualifies, and whether review fired or opted out.",
                 "A new review or redraft request changes path, not proof of favorable decision; report structured output validity separately from evidence disposition and model adoption.",
                 "Evaluate model calls and tokens separated main vs review, automatic reads and final submissions after completion; no tool or token budget inside algorithm."],
        inference="Development investigation of the effect of adding ASRS; no independent population claim, no replacement on the basis of results.",
        shared_night_token_cap=OVERNIGHT_CAP,cutoff_utc=DEADLINE,live_launcher_installed=False)
    write(out/"analysis-controls.json",controls)
    report=dict(provider_calls=0,official_scores_computed=0,labels_read=0,paid_launch_enabled=False,
                auxiliary_review_output_ceiling=16384,shared_diagnostic_output_ceiling=4096,
                algorithm_revision=plan["code_revision"],plan_id=plan["plan_id"],
                two_cases=frozen_cohort["cases"],target_class=frozen_cohort["target_class"],
                synthetic_workers=proof,safe_envelope=envelope(plan),shared_night_token_cap=OVERNIGHT_CAP,cutoff_utc=DEADLINE)
    write(out/"offline-verification.json",report)
    print("NIGHT_PREFLIGHT "+json.dumps(report),flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    main(parser.parse_args().out.resolve())
