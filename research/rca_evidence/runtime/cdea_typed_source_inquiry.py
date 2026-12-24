"""Voluntary, receipt-bound source-inventory inquiry, not a causal or stopping rule."""
from collections import defaultdict
from decimal import Decimal
from datetime import datetime
from fractions import Fraction
import re

VERSION = "typed-local-effect-source-inquiry-v1"
DIMENSION = "fs_write_bytes"
HEADER = "FILESYSTEM_WRITE_SURGE [fs_write_bytes]"
_NUMBER = r"[0-9]{1,15}(?:\.[0-9]{1,12})?"
_LINE = re.compile(re.escape(HEADER) + r" \| Normal=(" + _NUMBER +
                   r")B/s -> Current=(" + _NUMBER + r")B/s \((New Spike|\+" +
                   _NUMBER + r"%)\) \| Peak=(" + _NUMBER + r")B/s")


def reading(line):
    """Accept a positive change in like units only when its displayed values agree.

    A non-exact displayed percentage may be rounded; it simply does not
    qualify for this narrow inquiry. Fraction avoids default Decimal precision.
    """
    m = _LINE.fullmatch(line)
    if not m:
        return None
    before, current, change, peak = m.groups()
    before, current, peak = (Fraction(Decimal(n)) for n in (before, current, peak))
    if not (0 <= before < current <= peak):
        return None
    if change == "New Spike":
        if before != 0:
            return None
    elif not before or 100*(current-before) != before*Fraction(Decimal(change[1:-1])):
        return None
    return before, current, peak


def _scopes(raw, app):
    from code_semantic_review import scoped_service_alerts
    packet = scoped_service_alerts(raw, app)
    if packet is None:
        return []
    by_window = defaultdict(set)
    for row, parsed in packet["rows"]:
        for line in row["evidence"]:
            # Even malformed readings of this dimension block their own window;
            # another service, dimension, or clean window cannot vote them away.
            if "[fs_write_bytes]" in line:
                window=" ~ ".join(datetime.strptime(t,"%Y-%m-%d %H:%M:%S").isoformat(
                    sep=" ",timespec="seconds") for t in parsed["window"].split(" ~ "))
                by_window[window].add(reading(line))
    return [dict(app=app, dimension=DIMENSION, window=window)
            for window, values in sorted(by_window.items())
            if len(values) == 1 and None not in values]


def opportunities(ledger, registry, system, *, visible_refs=None, shown=()):
    """Pure peek: no file/cache probes, no tool execution, no ledger or offer mutation."""
    if type(system) is not str or not {"ListCodeFiles", "GetSourceCode"} <= set(registry):
        return []
    # A compact replay with missing action identity cannot certify that the
    # listing was never attempted. It does not change old evidence or verdicts.
    if any(not isinstance(e,dict) or not isinstance(e.get("tool"),str)
           or not e["tool"] or not isinstance(e.get("args"),dict) for e in ledger.entries):
        return []
    from tools.snapshot import BOUTIQUE_CODE_SERVICES, SYSTEM_CONFIG
    # Native create_k8s_tools registers both source operations only where
    # supported. Intersect actual system inventory with the native code catalog.
    config=SYSTEM_CONFIG.get(system)
    if config is None or ledger.namespace != config["default_namespace"]:
        return []
    from asrs_scheduling import observed_rows
    from asrs_code_defect import app_binding
    from native_semantic_acquisition import semantic_input_choices
    from performance_code_scope import semantic_source_checks
    from observation_helpers import decode_log
    alerts = [(e["step"], raw) for e, raw in observed_rows(ledger)
              if e["tool"] == "GetAlerts" and e["args"] == {}]
    if not alerts or len({raw for _, raw in alerts}) != 1:
        # In this immutable snapshot a changed response to the same read is
        # not an independent vote; do not choose one of two conflicting bodies.
        return []
    visible = None if visible_refs is None else set(visible_refs)
    effect_refs = [ref for ref, _ in alerts if visible is None or ref in visible]
    if not effect_refs:
        return []
    raw = alerts[0][1]
    envelope = decode_log(raw)
    if not isinstance(envelope, dict) or not isinstance(envelope.get("alerts"), list):
        return []
    names = {r["name"] for r in envelope["alerts"] if isinstance(r,dict) and
             r.get("type")=="Service" and isinstance(r.get("name"),str)}
    rows = []
    for app in sorted(names.intersection(config["app_services"], BOUTIQUE_CODE_SERVICES).difference(shown)):
        if any(e["tool"] in ("ListCodeFiles", "GetSourceCode") and
               e["args"].get("app_name") == app for e in ledger.entries):
            continue
        scopes = _scopes(raw, app)
        if not scopes:
            continue
        binding, _ = app_binding(ledger, app)
        if binding.verdict != "supported":
            continue
        bound = sorted(ref for ref in binding.positive if ref not in effect_refs and
                       (visible is None or ref in visible))
        if not bound:
            continue
        checks = semantic_source_checks(ledger, app, bound[-1])
        args = {"app_name": app}
        if len(checks) != 1 or (checks[0]["tool"], checks[0]["arguments"]) != ("ListCodeFiles", args):
            continue
        accepted = semantic_input_choices([], ledger, registry, None, scoped_source_offers=[checks])
        if not accepted or len(accepted[1]) != 1 or (accepted[1][0].tool, accepted[1][0].arguments) != ("ListCodeFiles", args):
            continue
        rows.append(dict(tool="ListCodeFiles", arguments=args,
                         basis_refs=sorted((bound[-1], effect_refs[-1])),
                         effect_scopes=scopes[:2],
                         **({"additional_clean_windows_omitted":len(scopes)-2} if len(scopes)>2 else {}),
                         scope="optional_source_inventory_for_comparison_not_execution_or_causal_proof"))
    return rows
