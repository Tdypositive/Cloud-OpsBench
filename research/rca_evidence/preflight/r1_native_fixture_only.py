"""Credential-free native SDK/guard fixture only. Exact frozen first batch."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

FROZEN="b02d4f0da77a4efb2886eb9162bc2887e41c0b55"
PLAN="82a29548105c87062ddf35c4cd64410e996e6a58cf5d0d50d36dfab10c840c46"
COHORT="271f22d781fb3baa40dbc4485b2f2a00b657093996944d5ceb1632d6895cbc86"
PRIOR="be94e126d8aaf940b9b566799289c8a5e4a1ec93e1eb565bc55605619832ef46"
WORKFLOW="rca-r1-native-zero-fee-preflight.yml"
PINNED={"openai":"2.44.0","pydantic":"2.13.4","pyyaml":"6.0.3","httpx":"0.28.1"}
SAFE_ENV=("PATH","HOME","LANG","LC_ALL","TMPDIR")
NO_KEYS=("RCA_API_KEY","OPENAI_API_KEY","DASHSCOPE_API_KEY",
         "CDEA_PROVIDER_SECRET","CDEA_LEDGER_TOKEN","RCA_TRACE_ARCHIVE_PASSPHRASE",
         "GH_TOKEN","GITHUB_TOKEN")
DRY_CHILD = """
import json,sys
from pathlib import Path
from route_cdea_guard_preflight import CHILD_FIREWALL, run_synthetic
plan=json.loads(Path(sys.argv[1]).read_bytes())
root=Path(sys.argv[2])
f=root/"firewall"
f.mkdir(mode=0o700)
(f/"sitecustomize.py").write_text(CHILD_FIREWALL)
r=run_synthetic(plan,root/"run",f,limit=5_000_000)
assert r["native_workers"]==r["synthetic_dispatches"]==r["scorer_input_eligible_arms"]==4
print(json.dumps({k:r[k] for k in ("native_workers","synthetic_dispatches")}))
"""


def check(ok):
    if not ok:
        raise SystemExit("First R1 dry preflight could not prove required scope")


def validate_lock(lock):
    found={}
    for row in lock.read_text().splitlines():
        parsed=re.fullmatch(r"([a-z0-9_-]+)==([0-9][a-z0-9.+]*) --hash=sha256:([a-f0-9]{64})",row)
        check(parsed is not None)
        name, version, digest=parsed.groups()
        name=re.sub("[-_]+","-",name)
        check(name not in found and digest!="0"*64)
        found[name]=version
    check(all(found.get(k)==v for k,v in PINNED.items()))
    return found


def verify_no_credentials():
    check(not any(os.environ.get(k) for k in NO_KEYS))


def fixture(plan_path, report):
    from continuous_stage import stage
    from native_main_experiment import ROOT, verify_plan
    import openai
    verify_no_credentials()
    check(openai.__version__==PINNED["openai"])
    p=verify_plan(ROOT,json.loads(plan_path.read_bytes()))
    check(p["plan_id"]==PLAN and p["cohort_sha256"]==COHORT and p["code_revision"]==FROZEN
          and p["automatic_retries"]==0 and p["stateful_cdea"]
          and not p.get("selective_asrs") and not p.get("shared_output_protocol"))
    check([(a["case"],a["arms"]) for a in p["assignments"]]==[
        ("boutique/performance/22",["native_cdea","native_baseline"]),
        ("boutique/codedefect/48",["native_cdea","native_baseline"])])
    with TemporaryDirectory() as d:
        dest=Path(d)
        stage(p,dest/"stage",WORKFLOW,PRIOR)
        env={k:v for k,v in os.environ.items() if k in SAFE_ENV}
        research=ROOT/"research/rca_evidence"
        env.update(PYTHONPATH=":".join(map(str,(dest/"stage",research/"runtime",research/"preflight"))),
                   PYTHONDONTWRITEBYTECODE="1")
        result=subprocess.run([sys.executable,"-c",DRY_CHILD,str(plan_path.resolve()),str(dest)],
                 env=env,cwd=ROOT,capture_output=True,text=True,timeout=500)
        check(result.returncode==0)
        data=json.loads(result.stdout)
    check(data==dict(native_workers=4,synthetic_dispatches=4))
    hashes=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
    lock=plan_path.with_name("r1_native_wheels.lock")
    check(os.environ.get("GITHUB_RUN_ATTEMPT")=="1" and
          re.fullmatch("[a-f0-9]{40}",os.environ.get("GITHUB_SHA","")) and
          re.fullmatch("[1-9][0-9]*",os.environ.get("GITHUB_RUN_ID","")))
    data.update(algorithm_revision=FROZEN,preflight_commit=os.environ["GITHUB_SHA"],
                run_id=os.environ["GITHUB_RUN_ID"],attempt=1,plan_id=PLAN,cohort_sha256=COHORT,
                lock_sha256=hashes(lock),provider_calls=0,official_cases_scored=0,
                ledger_writes=0,live_release_approved=False)
    with report.open("x") as file:
        file.write(json.dumps(data,sort_keys=True)+"\n")
    print(report.read_text())


if __name__=="__main__":
    verify_no_credentials()
    if len(sys.argv)==3 and sys.argv[1]=="validate-lock":
        validate_lock(Path(sys.argv[2]))
    elif len(sys.argv)==4 and sys.argv[1]=="smoke":
        fixture(Path(sys.argv[2]),Path(sys.argv[3]))
    else:
        raise SystemExit("Invalid no-fee fixture mode")
