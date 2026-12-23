"""Opaque pointers to exact, model-visible receipt excerpts; not findings."""
from hashlib import sha256
import json
import re

MENU_PREFIX = "Visible evidence spans [ID, tool, excerpt]: "
HANDLE = re.compile(r"ev_[0-9a-f]{20}")
MAX_OPTIONS = 6
MAX_EXCERPT = 112
_FOCUS = re.compile(r"\b(?:error|failed?|timeout|deadline|latency|loss|retransmission|return|exception|status)\b", re.I)


def _digest(text):
    return sha256(text.encode()).hexdigest()


def _stable(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _observed(visible, ref):
    if type(ref) is not int or ref == 0 or ref not in visible:
        return None
    entry, raw = visible[ref]
    if (entry.get("step") != ref or entry.get("status") != "observed" or entry.get("error")
            or not isinstance(raw, str) or _digest(raw) != entry.get("observation_sha256")):
        return None
    return entry, raw


def _span(ref, entry, raw, start, end):
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(raw):
        return None
    quote = raw[start:end]
    if (not quote.strip() or len(quote) > MAX_EXCERPT
            or raw.find(quote) != start or raw.find(quote, start + 1) != -1):
        return None
    identity=["visible-evidence-span-v1",ref,entry["tool"],entry["args"],entry["observation_sha256"],start,end,quote]
    token="ev_"+_digest(_stable(identity))[:20]
    return token, dict(ref=ref,start=start,end=end,quote=quote,
                       observation_sha256=entry["observation_sha256"],tool=entry["tool"],arguments=entry["args"])


_PLAIN_LIST_HEADERS = {
    ("NAME","READY","STATUS","RESTARTS","AGE"),
    ("NAME","TYPE","CLUSTER-IP","EXTERNAL-IP","PORT(S)","AGE"),
    ("NAME","READY","UP-TO-DATE","AVAILABLE","AGE"),
    ("NAME","DESIRED","CURRENT","READY","AGE"),
    ("NAME","STATUS","ROLES","AGE","VERSION"),
}


def _schema_only(span, raw):
    # A presentation column header is not a value of any resource. Scope this
    # narrowly to the unmodified native plain table renderer, not logs or YAML.
    if span["tool"] != "GetResources" or not isinstance(span["arguments"],dict):
        return False
    if any(span["arguments"].get(k) for k in ("output_yaml","output_wide","show_labels")):
        return False
    prefix = raw[:256]
    first, newline, _ = prefix.partition("\n")
    if not newline and len(raw) > len(prefix):  # Unrecognized long first line.
        return False
    first = first.rstrip("\r")
    return 0 <= span["start"] < span["end"] <= len(first) and tuple(first.split()) in _PLAIN_LIST_HEADERS


def _excerpt(ref, entry, raw):
    candidates=set()
    # Scan only bounded head/tail samples; use original offsets in the whole
    # exact receipt. Prefer short signal-bearing snippets, never a case ID,
    # service name, inferred candidate or answer label.
    for lo,hi in ((0,min(4096,len(raw))),(max(4096,len(raw)-2048),len(raw))):
        for m in re.finditer(r"[^\r\n]+",raw[lo:hi]):
            text=m.group()
            if not text.strip():
                continue
            start,end=lo+m.start(),lo+m.end()
            base=start
            for point in [None, *list(_FOCUS.finditer(text))[:4]]:
                a=start if point is None else max(start,base+point.start()-24)
                b=min(end,a+MAX_EXCERPT)
                piece=raw[a:b]
                a+=len(piece)-len(piece.lstrip())
                b-=len(piece)-len(piece.rstrip())
                if b-a>=5:
                    candidates.add((a,b))
    # Duplicate text in an observation is never a unique span.
    key=lambda p:(-bool(_FOCUS.search(raw[p[0]:p[1]])), -min(64,p[1]-p[0]), p[0], p[1])
    for a,b in sorted(candidates,key=key):
        result=_span(ref,entry,raw,a,b)
        if result is not None:
            return result
    return None


def _scope(entry):
    return _stable([entry["tool"],entry["args"]])


def _scope_versions(visible):
    versions={}
    for ref in visible:
        got=_observed(visible,ref)
        if got:
            entry=got[0]
            versions.setdefault(_scope(entry),set()).add(entry["observation_sha256"])
    return versions


def offer_spans(visible, previous):
    fresh=set(visible)-set(previous)
    # Dict insertion in visible_receipts mirrors archived observation order.
    # Negative CDEA receipt refs are not chronologically ordered by value.
    recent=list(reversed(visible))
    order=[r for r in recent if r in fresh]+[r for r in recent if r not in fresh]
    result={}
    hashes=set()
    versions=_scope_versions(visible)
    # Bound scanning work too, while allowing a few unsuitable receipts.
    for ref in order[:2*MAX_OPTIONS]:
        observed=_observed(visible,ref)
        if (not observed or observed[0]["observation_sha256"] in hashes
                or len(versions[_scope(observed[0])])!=1):
            continue
        span=_excerpt(ref,*observed)
        if span:
            token,record=span
            if token in result:
                return {}  # Any ambiguous menu fails closed.
            result[token]=record
            hashes.add(record["observation_sha256"])
        if len(result)>=MAX_OPTIONS:
            break
    # Filter the existing selection after its fixed slots/dedup, so a header
    # cannot nominate an unrelated runner-up row or a different older receipt.
    return {k:v for k,v in result.items() if not _schema_only(v, visible[v["ref"]][1])}


def menu_line(spans):
    return MENU_PREFIX+json.dumps([[k,v["tool"],v["quote"]] for k,v in spans.items()],
                                  ensure_ascii=False,separators=(",",":"))


def bind_handle(value, visible, spans):
    if not isinstance(value,str) or HANDLE.fullmatch(value) is None or value not in spans:
        return None
    saved=spans[value]
    observed=_observed(visible,saved.get("ref"))
    if not observed or len(_scope_versions(visible)[_scope(observed[0])])!=1:
        return None
    calculated=_span(saved["ref"],*observed,saved.get("start"),saved.get("end"))
    if calculated!=(value,saved):
        return None
    return saved
