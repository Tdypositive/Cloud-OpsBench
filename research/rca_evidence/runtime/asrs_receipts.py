"""Guard the archived receipt assessor against contradictory current responses."""
from functools import wraps


def request_conflicts(ledger, quota):
    """Find contradictory response codes for one scoped request in one capture.

    Only successfully decoded observations returned by quota.only are considered.
    Different captures, request IDs, targets and out-of-window records cannot be
    combined into a conflict. Equal response codes are not conflicting here.
    Other field-level conflicts remain the responsibility of the validators.
    """
    contexts = quota.only(ledger, "ReadReport")
    if len(contexts) != 1:
        return []
    _, report = contexts[0]
    namespace = ledger.namespace
    request_id = report.get("request_id")
    target = report.get("target")
    start = quota.instant(report.get("window_start"))
    end = quota.instant(report.get("window_end"))
    if (report.get("namespace") != namespace or not request_id or not target
            or not start or not end or start > end):
        return []
    groups = {}
    for record, raw in quota.only(ledger, quota.REQUEST_TOOL):
        when = quota.instant(raw.get("timestamp"))
        capture = raw.get("capture")
        audit_id = raw.get("observation_id")
        code = raw.get("http_status")
        if (record.arguments != {"request_id": request_id, "namespace": namespace}
                or raw.get("request_id") != request_id or raw.get("namespace") != namespace
                or raw.get("application") != target or not when or not start <= when <= end
                or not isinstance(capture, str) or not capture
                or not isinstance(audit_id, str) or not audit_id
                or (report.get("capture") and capture != report["capture"])
                or type(code) is not int or not 200 <= code <= 599):
            continue
        groups.setdefault(capture, {}).setdefault(code, set()).add(record.id)
    return [{"capture": capture, "request_id": request_id,
             "responses": [{"http_status": code, "refs": sorted(refs)}
                           for code, refs in sorted(codes.items())]}
            for capture, codes in sorted(groups.items()) if len(codes) > 1]


def guard_receipt_assessor(quota, assess):
    """Install before both ReceiptTools reuse and ReceiptASRS stop evaluation."""
    if getattr(assess, "_request_conflict_guard", False):
        return assess

    @wraps(assess)
    def guarded(ledger):
        conflicts = request_conflicts(ledger, quota)
        if conflicts:
            return quota.Assessment("competing", frozenset(), {
                "status": "conflicting_current_request_responses", "conflicts": conflicts})
        return assess(ledger)

    guarded._request_conflict_guard = True
    return guarded
