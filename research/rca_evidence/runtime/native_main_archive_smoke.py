"""Offline score/archive/replay test on actual scripted native harness traces."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path,PurePosixPath
import secrets
import subprocess
import tarfile
from tempfile import TemporaryDirectory

from native_main_experiment import ROOT,ARMS,arm_path,read,report,score
from private_trace_archive import collect,pack


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("runs",type=Path)
    args=p.parse_args()
    runs=args.runs.resolve()
    plan=read(runs/"plan.json")
    # Actual scripted fixture traces only. Production report/score must refuse.
    assert plan["model"]=="fixture" and len(plan["assignments"])==1
    for evaluator in (report,score):
        try:
            evaluator(ROOT,runs)
        except ValueError:
            pass
        else:
            raise AssertionError("Offline fixture admitted to live reporting")
    before=score(ROOT,runs,allow_fixture=True)
    assert before["scope"]=="offline_fixture_evaluator_test_not_experiment"
    assert before["common_scored_cases"]==1 and before["diagnostics"]["completed"]==4
    assert len(before["per_case_metrics"])==4 and len(before["paired_contrasts"])==5
    assert all(v==0 for v in (before["paired_interaction"][m] for m in ("JRA","CA","FA")))
    for row in before["per_case_metrics"]:
        assert set(("JRA","CA","FA"))<=row["metrics"].keys()
    assert before["diagnostics"]["arms"][ARMS[0]]["automatic_reads"]==0
    assert before["diagnostics"]["arms"][ARMS[2]]["automatic_reads"]==0
    assert before["diagnostics"]["arms"][ARMS[1]]["automatic_reads"]>0
    assert before["diagnostics"]["arms"][ARMS[3]]["automatic_reads"]>0
    from hard_pilot_analysis import analyze
    supplementary=analyze(ROOT,runs,before)
    assert supplementary["scored"]==4 and supplementary["common_scored_cases"]==1
    assert supplementary["independent_evidence_ratings_collected"]==0
    files,manifest=collect(runs)
    assert manifest["complete_arms"]==4 and not manifest["missing"]
    with TemporaryDirectory(prefix="native-main-archive-test-") as tmp:
        base=Path(tmp)
        sealed=base/"native-main.gpg"
        passphrase=secrets.token_hex(24)
        receipt=pack(runs,sealed,passphrase)
        assert receipt["encrypted"] and receipt["complete_arms"]==4
        assert hashlib.sha256(sealed.read_bytes()).hexdigest()==receipt["archive_sha256"]
        home=base/"gpg"
        home.mkdir(mode=0o700)
        raw=subprocess.run(["gpg","--homedir",str(home),"--batch","--no-tty",
            "--pinentry-mode","loopback","--passphrase-fd","0","--decrypt",str(sealed)],
            input=(passphrase+"\n").encode(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            env={"PATH":os.environ.get("PATH","/usr/bin:/bin")},check=True).stdout
        restored=base/"restored"
        restored.mkdir()
        recovered={}
        with tarfile.open(fileobj=io.BytesIO(raw),mode="r:gz") as tar:
            for member in tar:
                name=PurePosixPath(member.name)
                assert member.isfile() and not name.is_absolute() and ".." not in name.parts
                assert member.name not in recovered and member.size<=20_000_000
                recovered[member.name]=tar.extractfile(member).read()
        bound=json.loads(recovered.pop("archive-manifest.json"))
        assert bound==manifest and recovered==files
        for name,data in recovered.items():
            assert hashlib.sha256(data).hexdigest()==bound["sha256"][name]
            dest=restored/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(data)
        assert score(ROOT,restored,allow_fixture=True)==before
        # A missing arm remains missing, rather than being called an observed
        # wrong diagnosis or silently removed from the planned denominator.
        case=plan["assignments"][0]["case"]
        missing=arm_path(restored,case,ARMS[3])
        missing.rename(base/"withheld-arm")
        partial=score(ROOT,restored,allow_fixture=True)
        assert partial["planned_cases"]==1 and partial["common_scored_cases"]==0
        assert partial["diagnostics"]["completed"]==3
        assert partial["planned_outcomes"]["arms"][ARMS[3]]["outcome_counts"]=={"missing_run":1}
        missing_analysis=analyze(ROOT,restored,partial)
        assert missing_analysis["planned"]==4 and missing_analysis["scored"]==3
        assert missing_analysis["paired_accuracy"][ARMS[0]+"->"+ARMS[3]]["JRA"] is None
        assert collect(restored)[1]["complete_arms"]==3
        # Full model prompt receipts are captured equally in all arms.
        for arm in ARMS[:3]:
            journal=arm_path(restored,case,arm)/"model.jsonl"
            original=journal.read_bytes()
            requests=[json.loads(line) for line in original.splitlines() if line.strip()]
            assert requests and all(isinstance(row.get("prompt"),str) and
                hashlib.sha256(row["prompt"].encode()).hexdigest()==row["prompt_sha256"] for row in requests)
            requests[0]["prompt"]+=" modified"
            journal.write_text("".join(json.dumps(row)+"\n" for row in requests))
            try:
                report(ROOT,restored,allow_fixture=True)
            except ValueError:
                pass
            else:
                raise AssertionError("Tampered model prompt accepted")
            finally:
                journal.write_bytes(original)
        # Tampering with a source receipt must fail report validation.
        p=arm_path(restored,case,ARMS[1])/"observations.json"
        rows=read(p)
        rows[0]["observation"]+=" modified"
        p.write_text(json.dumps(rows))
        try:
            report(ROOT,restored,allow_fixture=True)
        except ValueError:
            pass
        else:
            raise AssertionError("Tampered raw observation accepted")
    print(json.dumps({"native_main_archive_roundtrip_verified":True,
        "official_evaluator_fixture_runs":4,"planned_denominator_missing_arm_verified":True,
        "archive_files":len(files),"byte_exact_recovery":True,
        "score_reproduced":True,"fixture_live_rejected":True,
        "tampered_observation_rejected":True,"tampered_prompt_rejected":True,"supplementary_full_receipt_verified":True,"partial_pair_not_imputed":True,"live_model_requests":0}))


if __name__=="__main__":
    main()
