"""One scoped comparison, not another index repeated at every native turn."""
from decimal import Decimal
import re

VALUE = r"([0-9]{1,12}(?:\.[0-9]{1,12})?)"
HEADER = "LATENCY_DEGRADATION [Slow Response]"
MAX_ITEMS = 8


def service_latency(source):
    """Only explicit matching service and quantile, same displayed milliseconds.

    Never reinterpret missing/mixed data, malformed peaks or a different
    service as a value on this target. Optional unprefixed legacy formats
    remain raw context unless the existing CPU validator already covers them.
    """
    if source.get("type") != "Service":
        return []
    lines = [s for s in source["evidence"] if s.startswith(HEADER)]
    if len(lines) != 1 or not lines[0].startswith(HEADER + " | "):
        return []
    pattern = (re.escape(source["name"]) + r"-(p(?:50|90|95|99))latency: Normal="
               + VALUE + r"ms -> Current=" + VALUE + r"ms \(\+[0-9]+(?:\.[0-9]+)?%\)")
    measurements = {}
    for part in lines[0].split(" | ")[1:]:
        match = re.fullmatch(pattern, part)
        if (not match or match[1] in measurements
                or not Decimal(match[3]) > Decimal(match[2]) > 0):
            return []
        measurements[match[1]] = dict(quantile=match[1], normal=match[2],
                                       current=match[3], unit="ms")
    return [measurements[k] for k in sorted(measurements)]


def app_node_context(question, facts, observed):
    """Keep service outcomes and node symptoms distinct in one alert window."""
    refs = set(question.get("basis_refs", ()))
    if not refs or not refs <= observed or not question.get("window"):
        return None
    apps = set(question.get("latency_scopes", ()))
    nodes = set(question.get("retransmission_scopes", ()))
    latency, retransmission = [], []
    for fact in facts:
        if (fact.get("window") != question["window"] or fact.get("ref") not in refs
                or fact.get("baseline_comparison") != "validated_aggregate_baseline_current"):
            continue
        target = fact["target"]
        if target in apps:
            for sample in fact.get("service_latency", []):
                latency.append(dict(sample, target=target, ref=fact["ref"]))
        elif target in nodes and "retransmission" in fact:
            retransmission.append(dict(fact["retransmission"], target=target, ref=fact["ref"]))
    if not latency or not retransmission:
        return None
    return dict(window=question["window"],
        service_latency_not_network_rtt=latency[:MAX_ITEMS],
        node_retransmission_not_loss_rate=retransmission[:MAX_ITEMS],
        omitted=sum(max(0, len(group)-MAX_ITEMS) for group in (latency, retransmission)),
        compare="Compare each service's change at the same quantile with its displayed placement, "
                "separately from where retransmission was observed. Neither is an executed path, "
                "cause or onset. Do not compare magnitudes across metrics or infer negatives from omissions.")
