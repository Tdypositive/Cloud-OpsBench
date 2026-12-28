"""Bounded static review locations, never proof of execution or a diagnosis."""
import re

# Preserve source offsets. Reject incomplete quoted text or block comments.
_TOKEN = re.compile(r'//[^\n]*|/\*.*?(?:\*/|\Z)|\x60[^\x60]*(?:\x60|\Z)|'
                    r'"(?:\\.|[^"\\\n])*(?:"|(?=\n)|\Z)|'
                    r"'(?:\\.|[^'\\\n])*(?:'|(?=\n)|\Z)", re.S)
_ID = r'[A-Za-z_][A-Za-z_0-9]*'
_CLOCK = (r'time\s*\.\s*(?:Since\s*\(\s*' + _ID + r'\s*\)|'
          r'Now\s*\(\s*\)\s*\.\s*Sub\s*\(\s*' + _ID + r'\s*\))')
_BOUND = (r'(?:[1-9][0-9_]*\s*\*\s*time\s*\.\s*(?:Nanosecond|Microsecond|Millisecond|Second|Minute|Hour)|'
          + _ID + r')')
_POLL = re.compile(
    r'\bfor\s*(?:\{\s*if\s+' + _CLOCK + r'\s*>=?\s*' + _BOUND +
    r'\s*\{\s*break\s*;?\s*\}\s*;?\s*\}|' +
    _CLOCK + r'\s*<=?\s*' + _BOUND + r'\s*\{\s*\})')


def locations(source):
    raw = source["text"]
    if not source["path"].endswith(".go") or len(raw) > 120000:
        return []
    parts, offset = [], 0
    for match in _TOKEN.finditer(raw):
        token = match.group()
        if token.startswith("/*"):
            if not token.endswith("*/") or len(token) < 4:
                return []
        elif not token.startswith("//") and (len(token) < 2 or token[-1] != token[0]):
            return []
        parts.append(raw[offset:match.start()])
        masked = re.sub(r'[^\n]', ' ', token)
        # An actual string operand must not disappear into whitespace.
        parts.append(masked if token.startswith("/") else "#"+masked[1:])
        offset = match.end()
    parts.append(raw[offset:])
    text = "".join(parts)
    result = []
    for m in _POLL.finditer(text):
        result.append(dict(ref=source["ref"], line_start=raw.count("\n",0,m.start())+1,
                           line_end=raw.count("\n",0,m.end())+1))
        if len(result) == 4:
            break
    return result


def polling_context(sources):
    spans = []
    for source in sources:
        spans.extend(locations(source))
        if len(spans) >= 4:
            break
    if not spans:
        return {}
    return {"clock_polling_review": {
        "locations": spans[:4],
        "scope": "static syntax only, inspect reachability, duration, actual work and competing resource pressure",
        "execution": "unverified"}}
