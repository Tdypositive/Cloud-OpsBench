"""Single-case entry for the unmodified native Agent and the CDEA/ASRS treatments."""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters import REPO, engine, model_configuration
from ledger import restore

ARMS = {
    "native_baseline": (False, False),
    "native_cdea": (True, False),
    "native_asrs": (False, True),
    "native_cdea_asrs": (True, True),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="Verify source integrity and load the native runtime; no model requests")
    run = commands.add_parser("run")
    run.add_argument("--case", required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--arm", choices=ARMS, default="native_cdea_asrs")
    run.add_argument("--model", default=os.environ.get("RCA_MODEL"))
    run.add_argument("--api-base")
    run.add_argument("--qwen", action="store_true")
    run.add_argument("--temperature", type=float, default=0.6)
    run.add_argument("--ceiling", type=int, default=200)
    run.add_argument("--diagnostic-tokens", type=int, default=2048)
    run.add_argument("--review-tokens", type=int, default=2048)
    run.add_argument("--authorize-live", action="store_true")
    args = parser.parse_args()
    if args.command == "check":
        with TemporaryDirectory() as work:
            count = restore(work)
        with engine(REPO):
            from native_baseline import native_module
            native_module(REPO)
        print(json.dumps({"source_paths_verified": count, "runtime_loaded": True, "live_model_requests": 0}))
        return
    if not args.authorize_live:
        parser.error("Explicit --authorize-live is required for a model run")
    from experiment_utils import validate_configuration
    settings = {"tools": args.ceiling, "models": args.ceiling,
                "diagnostic_tokens": args.diagnostic_tokens, "review_tokens": args.review_tokens}
    validate_configuration(args.model, args.temperature, args.qwen, settings)
    endpoint, secret = model_configuration(args)
    cdea, asrs = ARMS[args.arm]
    if not cdea and not asrs:
        from native_baseline import execute
        result = execute(REPO, args.case, args.output, model=args.model, temperature=args.temperature,
                         steps=args.ceiling, diagnostic_tokens=args.diagnostic_tokens,
                         qwen=args.qwen, endpoint=endpoint, secret=secret)
    else:
        from openai import OpenAI
        from native_treatment import execute
        with OpenAI(base_url=endpoint, api_key=secret, max_retries=0, timeout=60) as sdk:
            result = execute(REPO, args.case, args.output, cdea=cdea, asrs=asrs, settings=settings,
                             model=args.model, temperature=args.temperature, qwen=args.qwen, sdk=sdk)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
