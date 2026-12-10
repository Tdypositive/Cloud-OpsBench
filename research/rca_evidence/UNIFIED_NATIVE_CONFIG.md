# Unified configuration for subsequent native Agent experiments

Effective for new experiment plans on this development branch, not for historical frozen revisions.

| Parameter | Shared default |
|---|---|
| Model | qwen3.8-flash |
| Temperature | 0.0 |
| Qwen enable_thinking | false |
| Diagnostic generation cap | 4096 |
| ASRS review generation ceiling | 4096 |
| Maximum model requests per diagnosis | 200 |
| Maximum charged tool calls per diagnosis | 200 |
| Shared output format reminder | enabled |
| SDK automatic retries | 0 |
| Provider timeout | 60 seconds |

All four native arms share these settings; only acquisition and stopping treatments differ. Review requests occur only when ASRS is enabled. The existing native Agent, parser, evidence sources and official evaluator are unchanged. These are defaults for `runtime/native_main_experiment.py prepare` and the native baseline CLI. Qwen non-thinking transport is automatically selected for Qwen model names; explicit overrides remain available for reproducing controlled configurations. The plan records its actual values and the worker consumes the verified frozen plan rather than reading mutable defaults.

Prior round-specific protocols, authorization markers and frozen plans are historical; do not reuse them to launch a new experiment. The older three-case Hard development freeze guard and its workflows remain scoped to their historical settings. Any subsequent paid experiment must have a new preflight and explicitly authorized plan, with the new shared settings verified before launch. Changing sampling settings prevents a clean direct causal comparison of cost with the earlier rounds. Temperature zero reduces sampling randomness but does not guarantee identical trajectories. No new paid experiment is authorized by this document.
