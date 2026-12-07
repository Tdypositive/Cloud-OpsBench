"""Select the evidence and stopping scope for the common entry point."""

from functools import partial


def snapshot_hooks(engine):
    return partial(engine.component.ComponentASRS, component_rules=engine.component.load_rules(),
                   controller_route=True, template_route=True, workload_route=True)


def incident_hooks(engine, *, legacy=False):
    if legacy:
        return engine.target.CanonicalQuotaASRS
    return partial(engine.receipts.ReceiptASRS, reuse=True)
