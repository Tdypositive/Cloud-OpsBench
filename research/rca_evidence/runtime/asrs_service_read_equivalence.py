"""Compare same-Service local route inputs, without replacing raw receipts."""
import re

REQUIRED = ("Name", "Namespace", "Selector", "Port", "TargetPort", "Endpoints")
ANNOTATIONS = re.compile(r"^Annotations:[ \t]+(?:<none>|[A-Za-z0-9./_-]+:[ \t]+[^\x00-\x1f]+)$")


def route_view(raw, namespace, name):
    """Preserve everything except a single unambiguous one-line annotation."""
    if not isinstance(raw, str) or "\x00" in raw:
        return None
    lines = raw.splitlines()
    data = {}
    for field in REQUIRED:
        rows = [row[len(field)+1:].strip() for row in lines if row.startswith(field+":")]
        if len(rows) != 1 or not rows[0] and field != "Endpoints":
            return None
        data[field] = rows[0]
    if data["Name"] != name or data["Namespace"] != namespace:
        return None
    annotations = [i for i,row in enumerate(lines) if row.startswith("Annotations:")]
    if len(annotations) > 1:
        return None
    if annotations:
        at = annotations[0]
        if not ANNOTATIONS.fullmatch(lines[at]) or (at+1 < len(lines) and lines[at+1][:1].isspace()):
            return None
        lines.pop(at)
    # Intentionally retain type, labels, addresses, scope/time/version, events,
    # unknown fields and section text. No projection outside this local proof.
    return tuple(lines)


def same_service_route_read(rows, namespace, name):
    if not rows:
        return None, None
    if len({raw for _,raw in rows}) == 1:
        return rows[-1]
    views = [route_view(raw, namespace, name) for _,raw in rows]
    # Keep the original receipt and bytes; the view is never a new observation.
    return rows[-1] if None not in views and len(set(views)) == 1 else (None,None)
