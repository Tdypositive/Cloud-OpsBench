"""Freeze both sample-positive and portability development mini-pairs before scoring."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from native_main_experiment import ROOT, envelope, make_plan, verify_plan
from paired_cdea_development import install_denials
from route_cdea_paired_preflight import ARMS, SETTINGS, smoke
from run_development import write

EXPECTED_POOL="b5e9acd8c3f80f3221b0b759579c9d02882f03ec3d867da7d49408e37be1e01e"
EXPECT=[
    ["boutique/admission/17","boutique/admission/21"],
    ["boutique/infrastructure/3","boutique/infrastructure/38"],
]
TARGET=("unseen_admission_ordered_scope_controls","unseen_symmetric_component_scope_controls")
PROBE=[
    ["Did the original or augmented Agent read a correctly bound active ReplicaSet?",
     "Within-controller last occurrence comparison vs observed cross-controller distraction only.",
     "At-capture account plus exact quota display cross-check and actual prompt exposure/citation remain separate.",
     "Local proof cannot establish admission attempt coverage, account state at the older event, or global X."],
    ["Did root-cause search reach the same typed node/component scope and true peer check?",
     "Record stopped service, peer running, independent Node Ready condition and same-node Pod effect separately.",
     "Show candidate comparisons and actual proposal-driven/automatic actions. Healthy peer is not successful request evidence.",
     "Neither distinct captured service state nor matched Pod event proves service-wide or request-path causation."]
]


def main(cohort,idx,out):
    install_denials(ROOT)
    data=cohort.read_bytes()
    declared=json.loads(data)
    recon=sha256(json.dumps(declared["eligible_pools"],sort_keys=True,separators=(",",":")).encode()).hexdigest()
    assert declared["eligible_digest"]==recon==EXPECTED_POOL and declared["paired_minibatches"]==EXPECT
    assert declared["no_replacement_after_results"] and declared["each_case_arms"]==list(ARMS)
    assert len(set(sum(EXPECT,[])))==4
    out.mkdir(mode=0o700,exist_ok=False)
    (out/"cohort.json").write_bytes(data)
    plan=make_plan(ROOT,EXPECT[idx],cohort_digest=sha256(data).hexdigest(),model="qwen3.8-flash",
                   temperature=0.0,qwen=False,settings=SETTINGS,seed=20261214,provider_timeout_seconds=300,
                   shared_output_protocol=True,selected_arms=ARMS,stateful_cdea=True)
    verify_plan(ROOT,plan)
    assert envelope(plan)["planned_runs"]==4 and plan["automatic_retries"]==0
    assert not any(x["asrs"] for x in plan["arm_flags"].values())
    write(out/"plan.json",plan)
    with TemporaryDirectory() as tmp:
        proof=smoke(plan,Path(tmp))
    controls=dict(primary="Exact case-level official JRA on completed accepted native submissions. No replacement.",
        paired_unit="case",process=PROBE[idx],
        inference="Opportunity-stratified fixed development cohort, not a population sample; delivery is not adoption.",
        shared_night_token_cap=30_000_000,cutoff_utc="2026-12-14T04:00:00Z")
    write(out/"analysis-controls.json",controls)
    report=dict(provider_calls=0,official_scores_computed=0,labels_read=0,paid_launch_enabled=False,
        algorithm_revision=plan["code_revision"],plan_id=plan["plan_id"],two_cases=EXPECT[idx],target_class=TARGET[idx],
        mini_batch_index=idx,complete_pool_digest=EXPECTED_POOL,cohort_sha256=plan["cohort_sha256"],
        synthetic_workers=proof,safe_envelope=envelope(plan),shared_night_token_cap=30_000_000,cutoff_utc=controls["cutoff_utc"])
    write(out/"offline-verification.json",report)
    print("HOLDOUT_PLAN "+json.dumps(report),flush=True)


if __name__=="__main__":
    p=ArgumentParser()
    p.add_argument("--cohort",type=Path,required=True)
    p.add_argument("--index",type=int,choices=(0,1),required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    main(a.cohort,a.index,a.out)
