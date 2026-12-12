"""Encrypt replayable experiment traces locally; no upload or label access.

Raw traces can contain sensitive observations and model responses. Only
explicitly selected run files are collected, with byte hashes and missing
entries. Encryption is mandatory, using a separate caller-managed passphrase.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
from tempfile import TemporaryDirectory

from run_development import arm_path

ROOT_FILES = ("plan.json","execution_events.jsonl","provider_binding.json","run_errors.json")
ARM_FILES = ("result.json","trace.json","ledger.json","observations.json","reviews.json",
             "model.jsonl","advice.json","execution.json")
REQUIRED = frozenset(("result.json","trace.json","ledger.json","observations.json","reviews.json","model.jsonl"))


def collect(root):
    root=Path(root).resolve(strict=True)
    def safe(path):
        if any(p.is_symlink() for p in [path,*path.parents] if p.is_relative_to(root) and p!=root):
            raise ValueError("Symlink in replay input")
        return path.is_file() and path.resolve().is_relative_to(root)
    plan_path=root/"plan.json"
    if not safe(plan_path):
        raise ValueError("Missing frozen run plan")
    plan_bytes=plan_path.read_bytes()
    plan=json.loads(plan_bytes)
    native_main=plan.get("purpose")=="native_main_development_only_not_confirmatory"
    if native_main:
        from native_main_experiment import ARMS,arm_path as native_arm_path
        arms=plan["arms"]
        if (not isinstance(arms,list) or not arms or tuple(arms)!=tuple(a for a in ARMS if a in arms)
                or len({i["case"] for i in plan["assignments"]})!=len(plan["assignments"])
                or any(len(i["arms"])!=len(arms) or set(i["arms"])!=set(arms) for i in plan["assignments"])):
            raise ValueError("Invalid main experiment arms or incomplete assignment")
    files={"plan.json":plan_bytes}
    missing=[]
    for name in ROOT_FILES[1:]:
        path=root/name
        if safe(path):
            files[name]=path.read_bytes()
    for path in sorted(root.glob("run_errors_session_*.json")):
        if re.fullmatch(r"run_errors_session_\d{4}\.json",path.name) and safe(path):
            files[path.name]=path.read_bytes()
    seen=set()
    for item in plan["assignments"]:
        for arm in item["arms"]:
            key=(item["case"],arm)
            if key in seen or arm not in plan["arms"]:
                raise ValueError("Duplicate or unplanned arm")
            seen.add(key)
            base=native_arm_path(root,*key) if native_main else arm_path(root,*key)
            absent=[]
            names=ARM_FILES
            required=REQUIRED
            if native_main:
                required=REQUIRED | {"execution.json"}
                system,category,case_name=key[0].split("/")
                if arm=="native_baseline":
                    model=plan["model"]
                    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*",model) or ".." in model:
                        raise ValueError("Unsafe native model path")
                    native_trace=f"native/{system}/{model}/{category}/{case_name}/{case_name}.json"
                    # Original Agent does not maintain a research ledger.
                    required={"result.json","trace.json","model.jsonl","execution.json"}
                else:
                    native_trace=f"native/{case_name}.json"
                    required=required | {"advice.json"}
                required=required | {native_trace}
                names=ARM_FILES+(native_trace,)
            for name in names:
                path=base/name
                if safe(path):
                    files[path.relative_to(root).as_posix()]=path.read_bytes()
                elif name in required:
                    absent.append(name)
            if absent:
                missing.append({"case":key[0],"arm":key[1],"missing":absent})
    if not seen:
        raise ValueError("No planned arms")
    manifest={"schema":1,"scope":"private_replay_inputs_not_provider_request_headers",
              "planned_arms":len(seen),"complete_arms":len(seen)-len(missing),
              "missing":missing,"sha256":{k:hashlib.sha256(v).hexdigest() for k,v in sorted(files.items())}}
    return files,manifest


def pack(root, output, passphrase):
    """Create encrypted archive atomically; never overwrite or emit plaintext."""
    if not isinstance(passphrase,str) or len(passphrase)<16 or "\n" in passphrase or "\r" in passphrase:
        raise ValueError("Configure a separate archive passphrase (at least 16 characters)")
    root=Path(root).resolve(strict=True)
    output=Path(output).resolve()
    if output.is_relative_to(root) or output.exists():
        raise ValueError("Choose a new archive path outside the run directory")
    files,manifest=collect(root)
    output.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(prefix=".private-replay-",dir=output.parent) as tmp:
        temp=Path(tmp)
        plain=temp/"replay.tar.gz"
        sealed=temp/"replay.gpg"
        files["archive-manifest.json"]=json.dumps(manifest,sort_keys=True,indent=2).encode()
        with tarfile.open(plain,"w:gz") as tar:
            for name,raw in sorted(files.items()):
                member=tarfile.TarInfo(name)
                member.size=len(raw)
                member.mode=0o600
                tar.addfile(member,io.BytesIO(raw))
        # No key in argv, logs, archive, or GPG config. The child receives
        # only the passphrase via stdin; no inherited provider environment.
        cmd=["gpg","--homedir",str(temp),"--batch","--yes","--no-tty",
             "--pinentry-mode","loopback","--passphrase-fd","0","--cipher-algo","AES256",
             "--symmetric","--output",str(sealed),str(plain)]
        completed=subprocess.run(cmd,input=(passphrase+"\n").encode(),stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,env={"PATH":os.environ.get("PATH","/usr/bin:/bin")},check=False)
        if completed.returncode or not sealed.is_file():
            raise ValueError("Replay archive encryption failed")
        sealed.chmod(0o600)
        os.link(sealed,output)  # atomic, fails if another process created it
    return {"planned_arms":manifest["planned_arms"],"complete_arms":manifest["complete_arms"],
            "missing_arms":len(manifest["missing"]),"encrypted":True,"uploaded":False,
            "archive_sha256":hashlib.sha256(output.read_bytes()).hexdigest()}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runs",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    secret=os.environ.pop("RCA_TRACE_ARCHIVE_PASSPHRASE","")
    print(json.dumps(pack(args.runs,args.out,secret),sort_keys=True))


if __name__=="__main__":
    main()
