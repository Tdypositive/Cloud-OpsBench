"""Historical owner-read controls using the shared node filter comparison."""
from cdea_filters import (KEYS, LIMIT, allocation, compare, filters, labels, packet, screen,
                          template_labels)
from cdea_scoped_checks import description, scoped_read

__all__ = ["KEYS", "LIMIT", "allocation", "compare", "filters", "labels", "packet", "screen",
           "template_labels", "owner_plan"]


def owner_plan(ledger, registry, mode):
    if mode not in ("all","multiple"):
        raise ValueError(mode)
    s = screen(ledger)
    if not s or (mode=="multiple" and len(s["result"]["minimal"])<2):
        return None
    if scoped_read(ledger,{"replicasets"},s["owner"]) is not None:
        return None
    return description(ledger,registry,"bind_filters","replicaset",s["owner"],s["pod"],
                       "Does the observed Pod owner bind this comparison to one workload?")
