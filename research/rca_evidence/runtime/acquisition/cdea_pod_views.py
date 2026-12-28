"""Compare scoped Pod tables only to nominate a single object for a detail read."""
import re

from cdea_endpoint_discovery import inventory_map
from cdea_selector_context import _labels
from observation_helpers import RESOURCE_NAME, resource_type


def _view(args, raw):
    if not isinstance(raw, str) or set(args) - {
            "resource_type", "namespace", "name", "label_selector", "output_wide", "show_labels"}:
        return None
    wide, labels = args.get("output_wide", False), args.get("show_labels", False)
    if type(wide) is not bool or type(labels) is not bool or (wide and labels):
        return None
    lines = [line.split() for line in raw.splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    if wide:
        if not inventory_map(raw):
            return None
        width = 9 if len(lines[0]) > 7 else 7
    else:
        if lines[0] != "NAME READY STATUS RESTARTS AGE".split() + (["LABELS"] if labels else []):
            return None
        width = len(lines[0])
    result = {}
    for row in lines[1:]:
        if len(row) != width or row[0] in result or not re.fullmatch(RESOURCE_NAME, row[0]):
            return None
        if (not re.fullmatch(r"[0-9]+/[0-9]+", row[1]) or not re.fullmatch(r"[0-9]+", row[3])
                or not re.fullmatch(r"(?:[0-9]+[dhms])+", row[4])
                or (labels and row[5] != "<none>" and not _labels(row[5]))):
            return None
        result[row[0]] = tuple(row[1:5])
    return (wide, labels), result


def aligned_pod(ledger, replica):
    """Require agreement across all complete unfiltered views in this namespace."""
    if not replica or not re.fullmatch(RESOURCE_NAME, replica):
        return None
    views, refs, common = {}, [], None
    for e in ledger.entries:
        args = e["args"]
        if (e["tool"] != "GetResources" or args.get("namespace") != ledger.namespace
                or resource_type(args) != "pods" or args.get("label_selector") or args.get("name")):
            continue
        if e["status"] != "observed" or e.get("error") or not e["step"]:
            return None
        raw = ledger.raw(e["step"])
        view = _view(args, raw)
        if view is None:
            return None
        key, table = view
        if views.setdefault(key, raw) != raw or (common is not None and common != table):
            return None
        common = table
        refs.append(e["step"])
    if len(views) < 2:
        return None
    matches = [pod for pod in common if pod.startswith(replica + "-")]
    if len(matches) != 1 or common[matches[0]][1] != "Running":
        return None
    return matches[0], refs
