"""Select the evidence and stopping scope for the common entry point."""

from functools import partial

from asrs_quota_conditions import trace


def snapshot_hooks(engine):
    return partial(engine.component.ComponentASRS, component_rules=engine.component.load_rules(),
                   controller_route=True, template_route=True, workload_route=True)


def incident_hooks(engine, *, legacy=False):
    if legacy:
        return engine.target.CanonicalQuotaASRS
    receipts = engine.receipts

    class ShadowQuotaASRS(receipts.ReceiptASRS):
        """Log independent conditions at the actual assessment boundary; do not alter stopping."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            original = self.assess_current

            def assess_with_trace(ledger):
                finding = original(ledger)
                if self.events:
                    try:
                        details = trace(ledger, receipts.quota, receipts.admission_receipts)
                    except Exception as exc:
                        # A diagnostic-only observer must not change the frozen stopping policy.
                        details = {"trace_error": type(exc).__name__}
                    if "trace_error" not in details and hasattr(self, "registry") and hasattr(self, "tools"):
                        try:
                            from claim_review import action_key, select_check, validated_arguments
                            from asrs_runtime_plan import registered_plan
                            details["runtime_plan"] = registered_plan(
                                ledger, receipts.quota, self.registry, finding, details, self.tools.remaining,
                                select_check=select_check, validated_arguments=validated_arguments, action_key=action_key)
                        except Exception as exc:
                            details["runtime_plan_error"] = type(exc).__name__
                    self.events[-1].setdefault("asrs_shadow", []).append(details)
                return finding

            self.assess_current = assess_with_trace

    return partial(ShadowQuotaASRS, reuse=True)
