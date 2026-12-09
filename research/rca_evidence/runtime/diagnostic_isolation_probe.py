"""Test-only metadata canary and file-read tripwire for actual dispatch.

No benchmark file is modified. This is a scoped Python I/O test, not a
security sandbox or proof against arbitrary covert channels.
"""
import builtins
from contextlib import contextmanager
import io
import json
from pathlib import Path
from unittest.mock import patch

CANARY = "SYNTHETIC_RESULT_MUST_NOT_ENTER_DIAGNOSIS_4E92B7"


@contextmanager
def metadata_canary(case_dir):
    target = (Path(case_dir)/"metadata.json").resolve()
    original_builtin, original_io = builtins.open, io.open
    report = {"metadata_reads_intercepted":0,"label_read_attempts":0,"prompt_requests":0,"canary_leaks":0}
    def wrapper(original):
        def guarded(file, *args, **kwargs):
            if isinstance(file,int):
                return original(file,*args,**kwargs)
            path = Path(file).resolve()
            mode = args[0] if args else kwargs.get("mode","r")
            if "process-label" in path.parts:
                report["label_read_attempts"] += 1
                raise PermissionError("Diagnostic fixture attempted to access evaluation labels")
            if path != target:
                return original(file,*args,**kwargs)
            if mode not in {"r","rt","rb"}:
                raise PermissionError("Diagnostic fixture attempted to modify case metadata")
            with original(file,*args,**kwargs) as source:
                data=json.load(source)
            if "result" not in data:
                raise ValueError("Expected answer-bearing metadata for canary experiment")
            data["result"]={"fault_object":CANARY,"root_cause":CANARY,"canary":CANARY}
            report["metadata_reads_intercepted"] += 1
            text=json.dumps(data,ensure_ascii=False)
            return io.BytesIO(text.encode("utf-8")) if "b" in mode else io.StringIO(text)
        return guarded
    with patch("builtins.open",wrapper(original_builtin)),patch("io.open",wrapper(original_io)):
        yield report


def guarded_completion(completion, report):
    def call(**kwargs):
        report["prompt_requests"] += 1
        if CANARY in json.dumps(kwargs.get("messages",[]),ensure_ascii=False):
            report["canary_leaks"] += 1
            raise AssertionError("Answer canary leaked into a diagnostic or review model prompt")
        return completion(**kwargs)
    return call


def verify_isolation(report):
    if report["metadata_reads_intercepted"] <= 0 or report["prompt_requests"] <= 0:
        raise ValueError("Isolation probe did not exercise metadata and model prompt paths")
    if report["label_read_attempts"] or report["canary_leaks"]:
        raise ValueError("Diagnostic path attempted evaluation-label access or leaked the canary")
    return dict(report,scope="tested_dispatch_python_io_and_prompt_canary_only",live_model_requests=0)
