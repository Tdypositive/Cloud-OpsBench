"""Frozen selection for a one-read, offline prefix probe. No provider, score or cost input."""
from causal112 import isolated_node


def isolated(blocks, candidate, node, targets):
    """Require one exact target scope and a displayed single blocker for the node."""
    scopes = {target[0] for target in targets}
    if len(scopes) != 1:
        return []
    return [key for key,mask in blocks if key[0] in scopes
            and key[1].partition("@")[0] == candidate
            and isolated_node(mask,candidate,node)]


def pick(options, *, conflict=False, busy=False, repeat=False):
    if conflict or busy or repeat:
        return None
    choices = {item["key"] for item in options if item["isolated"]}
    return next(iter(choices)) if len(choices)==1 else None


def overlay_steps(rows, dep, yaml_refs, order):
    """Isolate the two receipts. Keep every other observation in native order."""
    kept = [r for r in rows if r["step_id"] not in yaml_refs]
    templates = [r for r in rows if r["step_id"] in yaml_refs]
    if len(templates)!=1 or order not in ("none","dep","yaml","dep_yaml","yaml_dep"):
        raise ValueError("Expected one unambiguous template and a valid control")
    extra = {"dep": [dep], "yaml":templates, "none":[]}
    return [dict(r,step_id=i) for i,r in enumerate(
        kept + [r for k in order.split("_") for r in extra[k]],1)]
