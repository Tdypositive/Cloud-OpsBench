"""Conservative snapshot response and decision record semantics."""

import copy
import json
import re
import tempfile
from pathlib import Path

SNAPSHOT_UNKNOWN = re.compile(
    r"^(?:no (?:matching|resources\b|[\w-]+ found\b|(?:recent|error) logs found\b)|"
    r"connection failed\b|error from server \(notfound\))",
    re.IGNORECASE,
)
TOOL_ERROR = re.compile(r"^(?:error\b|an unexpected error\b|traceback\b)", re.IGNORECASE)


def response_status(raw):
    """A return without proven completeness cannot establish absence."""
    if raw is None or raw == [] or raw == {}:
        return "unknown"
    if isinstance(raw, str):
        raw = raw.strip()
        if raw.casefold() in {"", "null", "none", "<none>", "[]", "{}"} or SNAPSHOT_UNKNOWN.match(raw):
            return "unknown"
        if TOOL_ERROR.match(raw):
            return "error"
    return "observed"


def record_decision(trace, decision, *, accepted_payload=None, validate_submit=None):
    """Return an evaluator-safe trace after an explicit controller decision.

    The caller supplies accepted_payload only after the evidence gate accepts
    that exact proposal. The validation callback checks the submission format.
    """
    reasons = {"accept": "submit", "abstain": "abstain", "max_steps": "max_steps",
               "format_incomplete": "format_incomplete", "continue": None}
    if decision not in reasons:
        raise ValueError(f"Unknown decision {decision!r}")
    previous = trace.get("decision")
    if previous in reasons and previous not in ("continue", decision):
        raise ValueError(f"The trace is already terminal with decision {previous!r}.")
    if decision == "accept":
        if not isinstance(accepted_payload, dict) or validate_submit is None:
            raise ValueError("Accept requires an explicit payload and a format validator.")
        if error := validate_submit(accepted_payload):
            raise ValueError(error)
        if previous == "accept" and trace.get("final_answer") != accepted_payload:
            raise ValueError("The accepted payload is already frozen.")
    elif accepted_payload is not None:
        raise ValueError("An accepted payload requires an accept decision.")

    result = copy.deepcopy(trace)
    for item in [result, *(result.get("steps") or ())]:
        if (draft := item.pop("final_answer", None)) is not None:
            item.setdefault("proposed_diagnosis", draft)
    result["decision"] = decision
    result["finished"] = decision != "continue"
    result["stop_reason"] = reasons[decision]
    if decision == "accept":
        result["final_answer"] = copy.deepcopy(accepted_payload)
    return result


def save_decision_trace(path, trace, decision, *, accepted_payload=None, validate_submit=None):
    """Write the evaluator-facing trace using an atomic replacement."""
    result = record_decision(trace, decision, accepted_payload=accepted_payload,
                             validate_submit=validate_submit)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(result, handle, ensure_ascii=False, indent=2)
        temporary.replace(path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)
    return result
