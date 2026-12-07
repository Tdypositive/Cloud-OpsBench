"""Scope and conflict checks shared by the archived receipt reuse and stop gates."""
from functools import wraps


def scoped_requests(ledger, quota):
    """Return the single report and admissible final request observations.

    This establishes report/request scope only, not the full B or L condition.
    """
    contexts = quota.only(ledger, "ReadReport")
    if len(contexts) != 1:
        return None, None, []
    report_record, report = contexts[0]
    namespace = ledger.namespace
    request_id = report.get("request_id")
    target = report.get("target")
    start = quota.instant(report.get("window_start"))
    end = quota.instant(report.get("window_end"))
    if (report.get("namespace") != namespace or not request_id or not target
            or not start or not end or start > end):
        return None, None, []
    rows = []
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
        rows.append((record, raw))
    return report_record, report, rows


def response_conflicts(rows):
    groups = {}
    for record, raw in rows:
        groups.setdefault(raw["capture"], {}).setdefault(raw["http_status"], set()).add(record.id)
    return [{"capture": capture, "request_id": rows[0][1]["request_id"],
             "responses": [{"http_status": code, "refs": sorted(refs)}
                           for code, refs in sorted(codes.items())]}
            for capture, codes in sorted(groups.items()) if len(codes) > 1]


def audit_field_conflicts(rows, quota):
    """Detect incompatible known fields of a single audit identity, not missing fields."""
    groups = {}
    for record, raw in rows:
        fields = groups.setdefault((raw["capture"], raw["observation_id"]), {})
        for field in ("service_uid", "failure_reason", "timestamp"):
            value = raw.get(field)
            if not isinstance(value, str) or not value:
                continue
            # The parser's comparable Instant is the authority; it need not be
            # datetime or hashable. Keep original text for trace output only.
            key = quota.instant(value) if field == "timestamp" else value
            if key is None:
                continue
            versions = fields.setdefault(field, [])
            for version in versions:
                if version["key"] == key:
                    version["value"] = min(version["value"], value)
                    version["refs"].add(record.id)
                    break
            else:
                versions.append({"key": key, "value": value, "refs": {record.id}})
    return [{"capture": capture, "audit_id": audit_id, "field": field,
             "versions": [{"value": row["value"], "refs": sorted(row["refs"])}
                          for row in sorted(versions, key=lambda row: row["value"])]}
            for (capture, audit_id), fields in sorted(groups.items())
            for field, versions in sorted(fields.items()) if len(versions) > 1]


def request_conflicts(ledger, quota):
    return response_conflicts(scoped_requests(ledger, quota)[2])


def guard_receipt_assessor(quota, assess):
    """Apply before both ReceiptTools reuse and ReceiptASRS stop evaluation."""
    if getattr(assess, "_request_conflict_guard", False):
        return assess

    @wraps(assess)
    def guarded(ledger):
        report_record, report, rows = scoped_requests(ledger, quota)
        refs = {record.id for record, _ in rows}
        scope = {"report_ref": getattr(report_record, "id", None),
                 "request_refs": sorted(refs), "report_bound": report is not None}
        conflicts = response_conflicts(rows)
        field_conflicts = audit_field_conflicts(rows, quota)
        if conflicts or field_conflicts:
            return quota.Assessment("competing", frozenset(), {
                "status": "conflicting_current_request_responses" if conflicts else "conflicting_request_audit_fields",
                "conflicts": conflicts, "audit_field_conflicts": field_conflicts, "request_scope": scope})
        finding = assess(ledger)
        proof = finding.proof | {"request_scope": scope}
        # A legacy verifier can otherwise accept a successful response outside the
        # capture specified by the report. Apply the same scope to both directions.
        if finding.status in {"supported", "refuted"} and (
                report is None or proof.get("request_ref") not in refs):
            return quota.Assessment("unresolved", frozenset(), {
                "status": "terminal_proof_outside_request_scope", "request_scope": scope,
                "rejected_proof": proof})
        return quota.Assessment(finding.status, finding.known, proof)

    guarded._request_conflict_guard = True
    return guarded
