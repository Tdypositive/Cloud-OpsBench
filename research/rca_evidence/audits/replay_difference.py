"""Bounded structural diagnostics for an already-failed strict replay comparison."""
import json


# Never emit arbitrary object keys, values, tool arguments or raw evidence.
_PUBLIC = frozenset({
    "step", "tool", "arguments", "status", "observation", "observation_sha256",
    "error", "source_step", "trigger", "decision", "read", "receipt", "action",
    "selected_signature", "selected_basis", "basis_refs", "scoped_capabilities",
    "observation_contract", "actual_diagnostic_effect", "candidate_read_outcome",
    "frames", "state", "A", "contribution", "later_binding_citations", "effect",
    "semantic_updates", "semantic_shadow", "projection", "interventions",
    "policy", "prompt_sha256", "scoped_witness_sources",
})
_FILES = frozenset({"advice.json", "observations.json", "online_evidence"})


def _first(old, new, path):
    if len(path) >= 10:
        return "depth_limit", path
    if isinstance(old, dict) and isinstance(new, dict):
        # Prefer changed shared fields to added metadata at this level.
        for key in sorted(old.keys() & new.keys()):
            if old[key] != new[key]:
                return _first(old[key], new[key], path + [key if key in _PUBLIC else "*"])
        for keys, kind in ((old.keys()-new.keys(), "removed"), (new.keys()-old.keys(), "added")):
            if keys:
                return kind, path + [min(keys & _PUBLIC, default="*")]
    if isinstance(old, list) and isinstance(new, list):
        for i, (a, b) in enumerate(zip(old, new)):
            if a != b:
                return _first(a, b, path + [i])
        if len(old) != len(new):
            return "length", path + [min(len(old), len(new))]
    return ("type" if type(old) is not type(new) else "value"), path


def require_equal(section, old, new):
    if section not in _FILES:
        raise ValueError("Unexpected replay section")
    if old != new:
        change, path = _first(old, new, [])
        print("MATRIX_REPLAY_DIFFERENCE " + json.dumps(
            dict(section=section, change=change, path=path)), flush=True)
        raise AssertionError("Strict replay mismatch")
