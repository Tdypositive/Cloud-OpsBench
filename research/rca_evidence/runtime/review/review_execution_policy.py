"""Native structured-review transport policy and execution outcome.

The primary diagnostic request is never modified here. For the current
experiment preserve the model's default thinking behavior in structured
reviews too; the independently configured review output ceiling is larger.
Only an explicit legacy opt-in disables Qwen thinking.
This module cannot qualify evidence or authorize a Submit.
"""

def review_parameters(parameters,model,legacy_qwen):
    result=dict(parameters)
    if legacy_qwen:
        extra=dict(result.get("extra_body") or {})
        extra["enable_thinking"]=False
        result["extra_body"]=extra
    else:
        result.pop("extra_body",None)
    return result


def failure_status(shadow):
    if not isinstance(shadow,dict):
        return None
    status=shadow.get("status")
    if status in {"semantic_review_incomplete_response","semantic_review_invalid_response"}:
        return "format_incomplete"
    if status in {"semantic_review_provider_failure","semantic_review_dispatch_unresolved"}:
        return "run_failure"
    return None
