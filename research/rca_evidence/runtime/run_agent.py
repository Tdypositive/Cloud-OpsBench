"""Run the v3.1 development Agent or restore its reproducibility artifacts."""

from argparse import ArgumentParser
from contextlib import nullcontext
import json
import os
from pathlib import Path

from adapters import REPO, engine, model_client
from asrs import incident_hooks, snapshot_hooks
from cdea import DEFAULT_TOOL_LIMIT
from ledger import evidence_ledger, restore


def decode(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def dispatch_incident(runtime, receipts, output, settings, sdk, *, legacy=False, strict=False):
    if legacy and strict:
        raise ValueError("Historical and strict ASRS modes are mutually exclusive")
    kernel, core, r = runtime.kernel, runtime.kernel.core, runtime.kernel.r
    namespace = receipts["report"]["namespace"]
    if receipts["request"]["request_id"] != receipts["report"]["request_id"]:
        raise ValueError("Report and request audit refer to different request IDs")
    output.mkdir(parents=True, exist_ok=False)
    state = core.CaseState("case", "boutique", runtime.request_question, max_steps=settings.models,
                           metadata={"namespace": namespace})
    ledger = evidence_ledger(core, namespace)
    registry = runtime.registry(receipts)
    description = core.render_tools_description(registry)
    parser = core.OutputParser()
    tools = (r.BudgetedTools(registry, ledger, state, settings) if legacy else
             runtime.receipts.ReceiptTools(registry, ledger, state, settings, reuse=True))
    model = runtime.model_class(r.with_token_limit(sdk, settings.diagnostic_tokens), state, output / "model.jsonl")
    agent = core.CaseBudgetModel(model, state)
    hook = incident_hooks(runtime, legacy=legacy, strict=strict)(ledger, tools, agent, registry, description, settings=settings,
                                                  review_model=r.ReviewView(model, sdk, settings))
    context = runtime.request_context(hook, description, namespace)
    skills = core.SymptomDagRegistry({}, {})
    core.CloudOpsHarness(context, agent, parser, tools, core.NativeCapture(), skills, hooks=hook).run_case(state)
    result = kernel.finish(output, "request-window", settings, state, parser, model, tools, ledger, hook, context)
    if not legacy:
        kernel.save(output / "receipt_reuse.json", tools.identity_reuses)
    return result


def main():
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    restore_parser = commands.add_parser("restore", help="Restore the indexed pilot archive")
    restore_parser.add_argument("output", type=Path)
    restore_parser.add_argument("--prefix", action="append", default=[])
    commands.add_parser("check", help="Check the packaged runtime and configured evidence rules")
    for name in ("snapshot", "incident"):
        mode = commands.add_parser(name)
        mode.add_argument("--output", required=True, type=Path)
        mode.add_argument("--model", default=os.environ.get("RCA_MODEL"))
        mode.add_argument("--api-base")
        mode.add_argument("--qwen", action="store_true", help="Pass Qwen's thinking setting to the endpoint")
        mode.add_argument("--temperature", type=float, default=0.6)
        mode.add_argument("--tools", type=int, default=DEFAULT_TOOL_LIMIT)
        mode.add_argument("--models", type=int, default=30)
        mode.add_argument("--diagnostic-tokens", type=int, default=550)
        mode.add_argument("--review-tokens", type=int, default=550)
        policies = ("historical", "strict", "bml_ablation", "observable_sufficient") if name == "snapshot" else ("historical", "strict")
        mode.add_argument("--asrs-policy", choices=policies, default="historical",
                          help="Strict requires all four conditions; bml_ablation is a local-attribution experiment only.")
        if name == "snapshot":
            mode.add_argument("--validator-advisor", action="store_true",
                              help="Enable observation-bound validator acquisition advice for the selected policy.")
            mode.add_argument("--acquisition", choices=("cdea", "direct_fill"), default="cdea")
            mode.add_argument("--case", required=True, help="Snapshot path relative to benchmark/, e.g. boutique/admission/41")
        else:
            mode.add_argument("--receipts", required=True, type=Path, help="Trusted collector's normalized quota-request receipts")
            mode.add_argument("--window", help="A named window when the JSON file has multiple windows")

    parser.add_argument("--data-root", type=Path, default=REPO)
    args = parser.parse_args()
    if args.mode == "restore":
        print(json.dumps({"restored": restore(args.output, prefixes=args.prefix)}))
        return
    with engine(args.data_root) as runtime:
        r = runtime.kernel.r
        if args.mode == "check":
            print(json.dumps({"snapshot": bool(snapshot_hooks(runtime)), "incident": bool(incident_hooks(runtime)),
                              "component_rules": sorted(runtime.component.load_rules())}))
            return
        settings = r.Settings(goal=r.INCIDENT_GOAL if args.mode == "incident" else r.SNAPSHOT_GOAL,
                              acquisition=getattr(args, 'acquisition', 'cdea'),
                              tools=args.tools, models=args.models, diagnostic_tokens=args.diagnostic_tokens,
                              review_tokens=args.review_tokens)
        from advisor_plan import validator_advice
        advisor_context = (validator_advice(runtime.component, runtime.component.load_rules(),
                              observable=args.asrs_policy == "observable_sufficient")
                           if args.mode == "snapshot" and args.validator_advisor else nullcontext())
        with advisor_context, model_client(args, runtime) as sdk:
            if args.mode == "snapshot":
                parts = Path(args.case).parts
                if len(parts) != 3 or parts[0] != "boutique" or not parts[2].isdecimal() or parts[1] in (".", ".."):
                    parser.error("The packaged snapshot route expects boutique/<fault-group>/<numeric-case>")
                import quota_online
                result = runtime.kernel.dispatch(args.case, args.output, settings, sdk, snapshot_hooks(runtime, strict=args.asrs_policy == "strict",
                                                                                     bml_ablation=args.asrs_policy == "bml_ablation",
                                                                                     observable=args.asrs_policy == "observable_sufficient"), quota_online.QuotaContext)
            else:
                supplied = decode(args.receipts)
                result = dispatch_incident(runtime, supplied[args.window] if args.window else supplied, args.output, settings, sdk,
                                           strict=args.asrs_policy == "strict")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
