"""Opt-in release of three official top-one binary metrics; no I/O or ground truth."""
ARMS = ("native_baseline", "native_cdea")
NAMES = ("CA", "FA", "JRA")

def missing(public):
    """Do not hide known official JRA when the optional component view is unavailable."""
    out = {}
    for arm in ARMS:
        data = public.get("arms", {}).get(arm, {})
        scored = data.get("planned") == 1 and data.get("official_scored") == 1
        out[arm] = {"CA": None, "FA": None, "JRA": data["official_correct"] if scored else None}
    return out

def validated(value, public):
    """Only a single predeclared pair. No variable names, text or arbitrary numeric values cross."""
    out = missing(public)
    try:
        if public["planned_pairs"] != 1 or public["planned_diagnoses"] != 2 or set(value) != set(ARMS):
            return out
        for arm in ARMS:
            m = value[arm]
            if type(m) is not dict or set(m) != set(NAMES):
                continue
            j = out[arm]["JRA"]
            if j is None or any(type(m[k]) is not int or m[k] not in (0, 1) for k in NAMES):
                continue
            if m["JRA"] == j == (m["CA"] & m["FA"]):
                out[arm] = {k: m[k] for k in NAMES}
    except (KeyError, TypeError, ValueError):pass
    return out

def from_result(plan, result, public):
    """Consume metrics that the original official score run has already computed."""
    try:
        one, = plan["assignments"]
        if len(one["arms"]) != 2 or set(one["arms"]) != set(ARMS):
            return missing(public)
        raw = {}; seen = set()
        for row in result["per_case_metrics"]:
            arm = row["arm"]
            if arm not in ARMS or arm in seen or row["case"] != one["case"]:
                return missing(public)
            seen.add(arm); m = row["metrics"]
            if all(type(m.get(k)) in (int, float) and m[k] in (0, 1) for k in NAMES):
                raw[arm] = {k: int(m[k]) for k in NAMES}
        for arm in ARMS:raw.setdefault(arm, {})
        return validated(raw, public)
    except (KeyError, IndexError, ValueError, TypeError):return missing(public)
