"""Inspect the completed focus pair without exporting raw observations or prompts."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import route_paid_readback as audit

PLAN = "4d9c9e8cd9cbfc26e71352285219052efe24c6aeba9a75af1e7279b4c3c9fc43"
REVISION = "527a176ff957825eb7b5e6b53c81637d375723e4"


def main():
    audit.SEALED_SHA = "1644d0bd38cd4ea8a5581df71a32d02f538d94acdb8648febb9ad45094e2a97f"
    with TemporaryDirectory() as temp:
        root = audit.unpack(Path(sys.argv[1]), Path(temp), os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE"))
        plan = audit.read(root/"plan.json")
        assert plan["plan_id"] == PLAN and plan["code_revision"] == REVISION
        import contextlib, io
        cases = [x["case"] for x in plan["assignments"]]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            replay = audit.replay_service(root, plan, cases)
        for item in replay:
            item.pop("details")
            print("FOCUS_REPLAY "+json.dumps(item),flush=True)
        for assignment in plan["assignments"]:
            case = assignment["case"]
            row = audit.for_case(root, case)
            folder = root/case/"native_cdea"
            advice = audit.read(folder/"advice.json")
            indexed = {r["read"]["receipt"]["step"]:r for r in advice
                       if (r.get("read") or {}).get("receipt")}
            ledger = audit.read(folder/"ledger.json")
            seen = set()
            for e in ledger:
                seen.add(audit.signature(e["tool"],e["args"]))
            row["unique_actions"] = len(seen)
            row["reads"] = len(ledger)
            for entry in row["automatic_reads"]:
                record = indexed[entry["receipt"]]
                entry["basis"] = audit.safe(record.get("discovery_basis"))
                entry["after_native_step"] = record.get("source_step")
            print("FOCUS_READBACK "+json.dumps(row),flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        for frame in traceback.extract_tb(exc.__traceback__):
            print(Path(frame.filename).name,frame.lineno)
        sys.exit("Readback error: "+type(exc).__name__)
