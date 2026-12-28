"""Interpret a paired same-draft R2 follow-up; no execution or label reads.

Callers must attest fingerprints from exact original messages, parsed
draft bytes and ordered tool receipts before the first valid Submit.
Fingerprint equality is an admission check, not authentication on its own.
Development, synthetic or incomplete tests must be named as such.
"""
from hashlib import sha256
import json
import re

H=re.compile(r"[a-f0-9]{64}")
FORMAT="format_only_control"
TREATMENT="asrs_stop_or_revision"
TOKEN_SCOPE="diagnostic_research_only"
FAILURES={"transport_failed","provider_failed","format_incomplete","execution_limit","missing"}
PAIR_FIELDS=("paired_prefix_sha256","paired_draft_sha256","paired_receipts_sha256")
ORIGINS={"real_archival","simulated","prospective_not_run","real_prospective"}


def fingerprint(value):
    return sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def pair_id(proposal):
    if not isinstance(proposal,dict):
        return None
    for k in ("fault_object","root_cause"):
        v=proposal.get(k)
        if not isinstance(v,str) or not v or v.strip()!=v:
            return None
    return proposal["fault_object"],proposal["root_cause"]


def _binary_score(x):
    return type(x) in (int,float) and x in (0,1)


def _arm_state(row):
    s=row.get("native_status")
    if s=="accept":
        if not row.get("native_submit_verified") or pair_id(row.get("final_lead")) is None:
            return "invalid_native_accept"
        if _binary_score(row.get("official_jra")):
            return "official_correct" if row["official_jra"]==1 else "official_incorrect"
        return "accepted_without_official_score"
    if row.get("native_submit_verified") or pair_id(row.get("final_lead")) is not None:
        return "invalid_unsubmitted_prediction"
    if s=="abstain":
        return "native_abstained"
    return s if s in FAILURES else "unknown_execution_state"


def assess(control,treatment,*,origin):
    interpretation=dict(scope=TOKEN_SCOPE,policy="same_first_native_draft_R2_v1",
                        acceptance_authorized=False,paired_official_jra_delta=None,
                        accuracy_gain_inferred=False,held_wrong_draft_is_not_correction=True,
                        post_submission_read_count=None,transition=None,why=[])
    if not isinstance(origin,str) or origin not in ORIGINS:
        return dict(interpretation,why=["origin_unattested"],paired=False)
    if (not isinstance(control,dict) or not isinstance(treatment,dict)
            or control.get("profile")!=FORMAT or treatment.get("profile")!=TREATMENT):
        return dict(interpretation,why=["missing_or_invalid_profiles"],paired=False,origin=origin)
    c,t=_arm_state(control),_arm_state(treatment)
    interpretation.update(control_state=c,treatment_state=t,origin=origin,
          original_reported_jra={k:r.get("official_jra") if _binary_score(r.get("official_jra")) else None
                                for k,r in (("control",control),("treatment",treatment))})
    why=[]
    for k in PAIR_FIELDS:
        x,y=control.get(k),treatment.get(k)
        if not isinstance(x,str) or not isinstance(y,str) or H.fullmatch(x) is None or x!=y:
            why.append(k+"_mismatch")
    cd,td=pair_id(control.get("first_draft_lead")),pair_id(treatment.get("first_draft_lead"))
    if not cd or cd!=td:
        why.append("first_ranked_draft_identity_mismatch")
    if (c not in {"official_correct","official_incorrect","accepted_without_official_score"}
            or cd!=pair_id(control.get("final_lead"))):
        why.append("control_did_not_submit_the_same_first_draft")
    if (not isinstance(control.get("first_draft_native_format_valid"),bool)
            or control["first_draft_native_format_valid"] is not True
            or treatment.get("first_draft_native_format_valid") is not True):
        why.append("first_draft_native_format_not_verified")
    if not (control.get("post_fork_additional_receipts")==0 and type(control.get("post_fork_additional_receipts")) is int):
        why.append("control_changed_after_fork")
    rc=treatment.get("post_fork_additional_receipts")
    if type(rc) is not int or rc<0:
        why.append("treatment_receipt_count_unverified")
    if t.startswith("invalid_"):
        why.append(t)
    if why:
        return dict(interpretation,paired=False,why=why)
    f=pair_id(treatment.get("final_lead"))
    switched=f is not None and f!=cd
    interpretation.update(paired=True,post_submission_read_count=rc,lead_changed=switched,
        phase="after_new_receipts" if rc else "unchanged_receipt_environment")
    scoring_actual=origin in {"real_archival","real_prospective"}
    if c in {"official_correct","official_incorrect"} and t in {"official_correct","official_incorrect"}:
        if scoring_actual:
            interpretation["paired_official_jra_delta"]=int(t=="official_correct")-int(c=="official_correct")
        if t==c:
            change="same_result_altered_lead" if switched else "same_lead_and_official_result"
        elif t=="official_correct" and switched:
            change="incorrect_to_correct_native_submission"
        elif t=="official_incorrect" and switched:
            change="correct_to_incorrect_native_submission"
        else:
            change="audit_inconsistent_same_lead_different_official_score"
            interpretation["paired_official_jra_delta"]=None
    elif t=="native_abstained":
        prefix={"official_correct":"correct","official_incorrect":"incorrect"}.get(c,"unscored")
        change=prefix+"_draft_withheld_not_a_scored_correction"
    elif t in FAILURES:
        change="incomplete_treatment_"+t
    else:
        change="unscored_paired_comparison"
    return dict(interpretation,transition=change,
                pair_is_single_case_not_generalized=True,
                controlled_stop_evidence_only=rc==0,
                official_scoring_allowed_from_this_audit=False)
