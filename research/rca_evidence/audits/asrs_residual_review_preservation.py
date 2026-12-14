"""Conservative shadow plan for reviewing the residual, not a review policy.

Only already-seen spans with no role in the first-stage exact citations
are marked for a possible experiment. Nothing is dropped from the
current native prompt and nothing is allowed to submit or stop.
"""
from copy import deepcopy
from inspect import signature
from code_semantic_review import validate_response
from asrs_review_residual_evidence import classify

SCOPE="possible_residual_review_input_preservation_not_acceptance"


def preservation_plan(prior, numbered, raw_comparison):
    def hold(reason):
        return dict(scope=SCOPE,status=reason,acceptance_authorized=False,actual_prompt_modified=False)
    covered=classify(prior,numbered)
    if covered["status"]!="partitioned":
        return hold(covered["status"])
    adapter={"optional_negative_reason":True} if "optional_negative_reason" in signature(validate_response).parameters else {}
    try:
        verified=validate_response(prior,raw_comparison,**adapter)
    except (ValueError,KeyError,AttributeError,TypeError):
        verified=None
    if (not isinstance(verified,dict) or verified.get("status")!="structurally_valid_code_assessment"
            or verified.get("comparative_verdict")!="code_more_supported"
            or verified.get("unknown_source_count")!=0
            or verified.get("reviewed_source_count")!=len(prior["sources"])
            or verified.get("native_acceptance_authorized") is not False):
        return hold("no_complete_positive_source_effect_comparison")
    leads=[r for r in numbered["candidates"] if r["id"]==numbered["lead"]]
    if (len(leads)!=1 or leads[0].get("root_cause")!=verified.get("selected_cause")
            or leads[0].get("fault_object")!="app/"+prior["app"]):
        return hold("comparison_does_not_match_numbered_lead")
    indicated=verified.get("code_indications")
    effect=verified.get("effect_ref")
    if not isinstance(indicated,list) or not indicated or type(effect) is not int:
        return hold("comparison_source_or_effect_citations_unbound")
    critical={r["ref"] for r in indicated}|{effect}|set(prior["binding_refs"]+prior["listing_refs"])
    if not critical<={r["ref"] for r in covered["rows"]}:
        return hold("critical_comparison_receipt_not_displayed_in_numbered_context")
    preserve=[]
    possible=[]
    for row in covered["rows"]:
        if row["ref"] in critical or row["coverage"]!="covered_same_receipt_text":
            preserve.append(row["id"])
        else:
            possible.append(row["id"])
    # This is custody bookkeeping for a future controlled experiment.
    # Neither list takes precedence over actual current native review.
    return dict(scope=SCOPE,status="partitioned" if possible else "full_context_still_needed",
                candidate_catalogue=deepcopy(numbered["candidates"]),lead=numbered["lead"],
                protected_native_review_span_ids=preserve,
                potential_compaction_span_ids=possible,
                acceptance_authorized=False,actual_prompt_modified=False)
