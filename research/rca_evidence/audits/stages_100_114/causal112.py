"""Read-only placement diagnostics. No verdict, recommendation or stopping authority."""
from collections import Counter
import re


def geometry(nodes, blocked, cause, remaining, residual_flag):
    """Separate finite coverage, shared blockers and per-candidate removal witnesses."""
    domain, rest = set(nodes), set(remaining)
    if (not domain or len(domain) != len(nodes) or not rest <= domain
            or len(rest) != len(remaining) or cause not in blocked):
        return None
    masks = {k:set(v) for k,v in blocked.items()}
    if any(not v <= domain or len(v) != len(blocked[k]) for k,v in masks.items()):
        return None
    counts = Counter(tuple(sorted(k for k,v in masks.items() if n in v)) for n in domain)
    own = masks[cause]
    cleared = {k: counts[(k,)] for k in masks}
    full = not counts[()]
    residual = bool(own and rest < domain and own == rest)
    return dict(size=len(domain), counts={k:len(v) for k,v in masks.items()},
                overlap=sum(n for keys,n in counts.items() if len(keys)>1),
                uncovered=counts[()], own=len(own), alone=own==domain,
                joint_only=full and not any(v==domain for v in masks.values()),
                relax=cleared, own_relax=cleared[cause],
                multiple=full and sum(bool(n) for n in cleared.values())>1,
                residual=residual, scope_flag=bool(residual_flag),
                scope_only=bool(residual_flag and not residual))


def event_signals(text, pod):
    """Triage exact object tokens, never equate a name or relative age with an attempt."""
    lines = text.splitlines() if text and pod else []
    matched = [line for line in lines if re.search(
        r"(?<![\w.-])(?:pod/)?"+re.escape(pod)+r"(?![\w.-])", line, re.I)]
    return dict(pod_line=bool(matched),
                scheduling=any(re.search(r"\bFailedScheduling\b",s) for s in matched),
                time_hint=any(re.search(r"\b\d{4}-\d\d-\d\dT\d\d:\d\d:",s) for s in matched),
                change_hint=any(re.search(r"\b(?:Updated|Patched|NodeNotSchedulable|NodeSchedulable)\b",s)
                                for s in matched))


def active_owner(raw, namespace, owner, replica):
    """Ownership and active revision only. The effective Pod spec remains separate."""
    if not all((raw,namespace,owner,replica)):
        return False
    def one(field):
        matches = re.findall(r"(?m)^"+field+r":[ \t]*(\S+)", raw)
        return matches[0] if len(matches)==1 else None
    return (one("Name")==owner and one("Namespace")==namespace
            and one("NewReplicaSet")==replica)


def sourced_followups(old, new, key, ref):
    """A fresh, admitted, same-target wire must cite this specific receipt."""
    return sorted({action for target, action, basis in new
                   if target==key and basis==ref and action not in {a for _,a,_ in old}})


def isolated_node(blocked, cause, node):
    """The node is blocked by exactly this displayed filter, independent of event order."""
    return node in blocked.get(cause,()) and not any(
        node in v for k,v in blocked.items() if k!=cause)
