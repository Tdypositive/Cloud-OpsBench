"""Bound route vs declared probe; no indirect network branch or ASRS. Offline only."""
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
        cases=["boutique/service/25","boutique/service/53"],
        target_class="local_route_closure_and_selector_preservation",
        prior_offline_probes=[49165143102,49165580132,49165996333,49166130509],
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
        process=["Primary: official exact top-1 win/tie/loss for each predeclared case; no replacement or score of interrupted arms.",
                 "Separate: tested route versus preservation, all opportunities and misses in both trajectories.",
                 "Native targeted Service detail and same-namespace wide Pod inventory BEFORE any extra reads; record whether both were ever available together.",
                 "Opportunity: ordinary Deployment with same-label selector, one endpoint mapping and a numeric target or protocol difference with declared ready port.",
                 "Additional Pod and ReplicaSet action provenance, actual read success, visibility at next request and B/M/L attribution by receipt.",
                 "Verified local route comparison delivered, selector-template only, structured citation, returned rank and verdict are different outcomes.",
                 "Incorrect first rank or missed third-place pair remains reported; absence of opportunity is not algorithm failure or effect proof.",
                 "Original vs new CDEA native calls, automatic calls, stalls before Submit, totals, time and provider usage coverage; no algorithmic resource condition."],
        inference="Opportunity-based development checks on one protocol and one selector control; no generalization, no ASRS or claim of independent population sampling.",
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
