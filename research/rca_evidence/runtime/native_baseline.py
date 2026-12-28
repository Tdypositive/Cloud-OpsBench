"""Run the unmodified Cloud-OpsBench skill Agent via its own run_case.

This entry point deliberately does not restore the research runtime, inject
an Advisor, apply a stopping hook, or change prompts, tools or predictions.
The only transport change is the shared experiment's zero retry / timeout
configuration. Private native traces and request accounting are retained.
Run in an isolated process; never mix native and archived module imports.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch
from rca_layout import activate

activate()

from shared_output_protocol import add_reminder


ROOT=Path(__file__).resolve().parents[3]


def native_module(root):
    root=Path(root).resolve()
    native=root/"agents/cloudops_skill_agent"
    sys.path.insert(0,str(native))
    spec=importlib.util.spec_from_file_location("_original_cloudops_run",native/"run.py")
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if Path(module.CloudOpsHarness.run_case.__code__.co_filename).resolve()!=native/"harness/harness.py":
        raise RuntimeError("Native harness identity mismatch")
    if Path(module.ContextBuilder.build.__code__.co_filename).resolve()!=native/"harness/context.py":
        raise RuntimeError("Native context identity mismatch")
    return module


def execute(root,case,output,*,model,temperature,steps,diagnostic_tokens,qwen,endpoint,secret,fixture=None,shared_output_protocol=True,provider_timeout_seconds=180):
    import re
    from openai import APIStatusError
    if type(provider_timeout_seconds) is not int or provider_timeout_seconds<=0:
        raise ValueError("Invalid provider timeout")
    if type(shared_output_protocol) is not bool:
        raise ValueError("Expected boolean shared output protocol")
    if not re.fullmatch(r"boutique/[a-z_]+/[0-9]+",case):
        raise ValueError("Invalid explicit case")
    if type(steps) is not int or steps<=0 or type(diagnostic_tokens) is not int or diagnostic_tokens<=0:
        raise ValueError("Invalid shared budget")
    root=Path(root).resolve()
    output=Path(output).resolve()
    output.mkdir(parents=True,exist_ok=False,mode=0o700)
    module=native_module(root)
    system,category,name=case.split("/")
    config={"model":{"model":model,"provider":"openai_compatible","api_base":endpoint,
                     "api_key":secret,"temperature":temperature,"max_tokens":diagnostic_tokens,
                     "timeout":provider_timeout_seconds,**({"enable_thinking":False} if qwen else {})},
            "diagnosis":{"system":system,"fault_category":category,"case_name":name,
                         "dataset_root":str(root),"save_root":str(output/"native"),
                         "max_iterations":steps}}
    runner=module.build_model_runner(config["model"])
    client=runner.client
    transport=client.with_options(max_retries=0,timeout=provider_timeout_seconds)
    actual=fixture if fixture is not None else transport.chat.completions.create
    journal=output/"model.jsonl"
    requests=[]
    halted=False
    def charged(**kwargs):
        nonlocal halted
        # Native harness may continue after an invalid provider response.
        # Do not send additional requests after a terminal provider failure.
        if halted or len(requests)>=steps:
            raise RuntimeError("Shared transport boundary reached")
        row={"round":len(requests)+1,"request_kind":"native_diagnostic",
             "prompt_sha256":hashlib.sha256(kwargs["messages"][0]["content"].encode()).hexdigest()}
        if os.environ.get("RCA_CAPTURE_MODEL_PROMPTS")=="1":
            row["prompt"]=kwargs["messages"][0]["content"]
        try:
            if fixture is None:
                from overnight_budget import guard
                response=guard(actual, endpoint=endpoint, timeout=provider_timeout_seconds,
                               payload=kwargs)
            else:
                response=actual(**kwargs)
            choice=response.choices[0] if response.choices else None
            usage=getattr(response,"usage",None)
            row.update(status="received",text=choice.message.content if choice else None,
                       finish_reason=choice.finish_reason if choice else None,
                       model=response.model,response_id=response.id,
                       usage=usage.model_dump(mode="json") if usage else None)
            return response
        except APIStatusError as exc:
            row.update(status="api_rejected",http_status=exc.status_code)
            halted=True
            raise
        except Exception as exc:
            row.update(status="run_failure",error_type=type(exc).__name__)
            halted=True
            raise
        finally:
            requests.append(row)
            with journal.open("a",encoding="utf-8") as f:
                f.write(json.dumps(row,ensure_ascii=False)+"\n")
    runner.client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=charged)))
    try:
        registry=module.SymptomDagRegistry.load(module.PROJECT_ROOT/"harness"/"skills"/system,expected_system=system)
        case_path=root/"benchmark"/case
        if shared_output_protocol:
            original_build=module.ContextBuilder.build
            def build(builder,state):
                return add_reminder(original_build(builder,state),True)
            with patch.object(module.ContextBuilder,"build",build):
                module.run_case(config,case_path,runner,registry)
        else:
            module.run_case(config,case_path,runner,registry)
    finally:
        transport.close()
        client.close()
    trace_path=output/"native"/system/model/category/name/(name+".json")
    trace=json.loads(trace_path.read_text(encoding="utf-8"))
    if len(requests)>steps or trace["current_step"]>steps:
        raise ValueError("Native execution exceeded shared budget")
    status="run_failure" if halted else "accept" if trace["stop_reason"]=="submit" else "max_steps"
    predictions=json.loads(trace["final_answer"])["top_3_predictions"] if status=="accept" else []
    # Copy byte-for-byte, so the official scorer sees exactly the native trace.
    (output/"trace.json").write_bytes(trace_path.read_bytes())
    result={"case":case,"status":status,"predictions":predictions,
            "tools":sum(s.get("action_type")=="tool" for s in trace["steps"]),
            "model_calls":len(requests),"native_steps":trace["current_step"],
            "settings":{"tools":steps,"models":steps,"diagnostic_tokens":diagnostic_tokens},
            "native_entry":"agents/cloudops_skill_agent/run.py:run_case",
            "cdea":False,"asrs":False,"fixture":fixture is not None}
    (output/"result.json").write_text(json.dumps(result,sort_keys=True),encoding="utf-8")
    return result


def main():
    from adapters import model_configuration
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case",required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--model",required=True)
    p.add_argument("--temperature",type=float,default=0.0)
    p.add_argument("--steps",type=int,required=True)
    p.add_argument("--diagnostic-tokens",type=int,default=4096)
    p.add_argument("--qwen",action=argparse.BooleanOptionalAction,default=False,
                   help="Legacy opt-in: explicitly disable Qwen thinking; default omits enable_thinking")
    p.add_argument("--api-base")
    p.add_argument("--provider-timeout-seconds",type=int,default=180)
    p.add_argument("--shared-output-protocol",action=argparse.BooleanOptionalAction,default=True)
    p.add_argument("--authorize-live",action="store_true")
    args=p.parse_args()
    if not args.authorize_live:
        p.error("Explicit live authorization required")
    endpoint,secret=model_configuration(args)
    result=execute(ROOT,args.case,args.output,model=args.model,temperature=args.temperature,
                   steps=args.steps,diagnostic_tokens=args.diagnostic_tokens,
                   qwen=args.qwen,
                   endpoint=endpoint,secret=secret,shared_output_protocol=args.shared_output_protocol,
                   provider_timeout_seconds=args.provider_timeout_seconds)
    print(json.dumps({k:result[k] for k in ("case","status","tools","model_calls","native_entry","cdea","asrs")}))


if __name__=="__main__":
    main()
