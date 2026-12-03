"""Canonical candidate IDs and server-resolved references to tool observations."""

import re


def object_token(value, text):
    return re.search(r"(?<![\w.-])" + re.escape(str(value)) + r"(?![\w.-])", text) is not None


def target_id(proposal):
    kind, name = proposal.get("target_kind"), proposal.get("target_name")
    legacy = proposal.get("target")
    if kind is not None or name is not None:
        if not all(isinstance(value, str) and value.strip() for value in (kind, name)):
            return None
        target = f"{kind.strip()}/{name.strip()}"
        if legacy is not None and legacy_target(legacy) != target:
            return None
        return target
    return legacy_target(legacy)


def legacy_target(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if re.fullmatch(r"(?:app|node|namespace)[:/][\w.-]+", value):
        return value.replace(":", "/", 1)
    return None


def hypothesis_id(value):
    if not isinstance(value, str):
        return None
    mechanism, sep, target = value.partition("@")
    target = legacy_target(target) if sep else None
    return f"{mechanism}@{target}" if mechanism and target else None


def public_observation(record, parsed):
    lines = record.text.splitlines()
    # Plain text with integer line numbers lets the program retrieve original
    # text. Failed and ambiguous observations have no selectable evidence.
    return {"id": record.id, "tool": record.tool, "arguments": record.arguments, "status": record.status,
            "lines": [f"{index} {line}" for index, line in enumerate(lines, 1)] if record.status == "recorded" else [],
            "parsed_fields": parsed}


def resolve_citations(citations, records, *, allow_question=False):
    if not isinstance(citations, list) or not citations or len(citations) > 24:
        return None
    resolved = []
    for citation in citations:
        if not isinstance(citation, dict):
            return None
        ref, quote = citation.get("observation_id"), citation.get("quote")
        record = records.get(ref) if isinstance(ref, str) else None
        if not record or record.status != "recorded" or (record.tool == "Incident" and not allow_question):
            return None
        if "start_line" in citation or "end_line" in citation:
            start, end = citation.get("start_line"), citation.get("end_line")
            lines = record.text.splitlines(keepends=True)
            if not (type(start) is int and type(end) is int and 1 <= start <= end <= len(lines) and end - start < 16):
                return None
            excerpt = "".join(lines[start - 1:end]).rstrip("\r\n")
            if quote is not None and quote != excerpt:
                return None
            quote = excerpt
        if not isinstance(quote, str) or not quote.strip() or quote not in record.text or "[REDACTED]" in quote:
            return None
        item = {"observation_id": ref, "quote": quote}
        if item not in resolved:
            resolved.append(item)
    return resolved
