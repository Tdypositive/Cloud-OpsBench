"""No live transport. Rehearse the actual paired workers with archived responses."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from contextlib import redirect_stdout
from io import StringIO

from branch_execution import execute_guarded, native_spec
from branch_ledger import SELECT, REPO, RESERVE, approval, batch_id, digest, fold, need, canonical
from node_event_preflight import Memory, Fixture, read
from state_online import native, budget, panel, SAMPLE


def prepare(temp, cases, flags):
    cohort = temp / "cohort.json"
    cohort.write_bytes(canonical(dict(schema=1, purpose="development_only_not_confirmatory_test",
                                      cases=cases)))
    path = temp / "study.json"
    cli = [sys.executable, "-B", native.__file__]
    subprocess.run(cli + ["prepare", "--cohort", str(cohort), "--plan", str(path),
                          "--seed", "117", "--ceiling", "40", "--diagnostic-tokens", "4096",
                          "--arms", "native_baseline", "native_cdea", "--evidence-guidance",
                          "--address-guidance", "--gap-lifecycle", *flags], check=True)
    subprocess.run(cli + ["preflight", "--plan", str(path)], check=True)
    return read(path)


def reject(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("Accepted invalid tracking data")


def mutations(out, study, case):
    arm = "native_cdea"
    path = native.arm_path(out, case, arm)

    def change(name, mutate):
        file = path / name
        old = file.read_bytes()
        obj = json.loads(old)
        mutate(obj)
        try:
            file.write_bytes(canonical(obj))
            reject(lambda: native.arm_record(path, case, arm, study))
        finally:
            file.write_bytes(old)

    change("execution.json", lambda x: x.pop("supplement_version"))
    change("result.json", lambda x: x.update(supplemental_reads=0))
    change("gap_history.json", lambda x: x["frames"].pop())
    change("supplement.json", lambda x: x.extend(x[:1]))
    change("supplement.json", lambda x: next(e for e in x if e["charged"]).update(ref=-100))
    change("observations.json", lambda x: next(e for e in x if e["step"] < 0).update(observation=""))
    change("ledger.json", lambda x: x.reverse())
    change("advice.json", lambda x: x[0].update(reason="fake"))
    # Also exercise the verifier after the journal/trace identity checks.
    steps = read(path / "trace.json")
    obs = read(path / "observations.json")
    first = -next(e["step"] for e in obs if e["step"] < 0)
    from native_treatment import verify_tracking

    def replay():
        verify_tracking(native.ROOT, case, path, steps, read(path / "ledger.json"), obs,
                        read(path / "advice.json"), read(path / "result.json"),
                        supplemental=True, selective=False)
    replay()
    prompt = steps["steps"][first]["prompt"]
    steps["steps"][first]["prompt"] = steps["steps"][first - 1]["prompt"]
    reject(replay)
    steps["steps"][first]["prompt"] = prompt
    steps["steps"][first - 1]["prompt"] = prompt
    reject(replay)


def run(temp):
    with redirect_stdout(StringIO()):
        saved, _ = panel(temp / "history")
    # One case with an admitted read, one where v3 retains control.
    cases = [SAMPLE[17], SAMPLE[30]]
    for mode, flags in (("direct", ["--supplemental-checks"]),
                        ("tracking", []),
                        ("selective", ["--supplemental-checks", "--selective-supplement"])):
        folder = temp / mode
        folder.mkdir()
        run_mode(folder, saved, cases, mode, flags)
    print("Tracking117 OK")


def run_mode(temp, saved, cases, mode, flags):
    study = prepare(temp, cases, flags)
    need(study["selective_supplement"] == (mode == "selective")
         and study["supplemental_checks"] == (mode != "tracking"), "CLI flags")
    if mode == "direct":
        for edits in (dict(supplemental_checks=False), dict(gap_lifecycle=False),
                      dict(selective_supplement=True), dict(state_summary_pair=True),
                      dict(supplemental_checks=1), dict(address_guidance=False)):
            reject(lambda: native.verify_plan(native.ROOT, dict(study, **edits)))
    source = os.environ["GITHUB_SHA"]
    limit, seq, slots = native_spec(native, native.ROOT, study)
    need(limit == 40 and len(slots) == 160 and study["code_revision"] == source, "Scope")
    auth = digest(["offline-only", study["plan_id"]])
    pid = batch_id(SELECT, auth, study["plan_id"])
    plan = dict(plan_id=pid, kind="native", phase="117", study=study)
    a = dict(owner=SELECT, repo=REPO, plan=pid, source_commit=source, auth_id=auth,
             calls=len(slots), batch_cap=5_000_000, reserve=RESERVE, slots=slots, kind="native",
             model=budget.MODEL, timeout=180, study_id=study["plan_id"], plan_document_sha256=digest(plan))
    # SELECT here belongs only to the existing in-memory ledger fixture.
    store = Memory(a)
    env = dict(GITHUB_REF="refs/heads/" + SELECT, GITHUB_REPOSITORY=REPO, GITHUB_RUN_ATTEMPT="1",
               GITHUB_ACTOR_ID="150166460", GITHUB_RUN_ID="001170")

    def balance():
        return fold(store.doc, read(store.home / "opening.json"), SELECT, store.doc["opening"])

    before = balance()
    sdk = Fixture([s for case, arm in seq for s in saved[case]])
    out = temp / "mock"
    try:
        result = execute_guarded(store=store, env=env, at=source, approved_digest=approval(a, SELECT, pid),
                                 code=native.ROOT, revision=source, plan=plan, output=out,
                                 budget=budget, sdk=sdk, native=native)
    except Exception:
        for log in sorted(out.glob("worker-*.txt")):
            for line in log.read_text().splitlines():
                if line.startswith(("  File ", "ValueError:", "RuntimeError:", "AttributeError:",
                                    "KeyError:", "TypeError:", "ModuleNotFoundError:", "ImportError:")):
                    print(line[:180])
        raise
    after = balance()
    need(result["requests"] == sdk.calls == sum(len(saved[c]) for c, arm in seq), "Request drift")
    need(before["open_new"] == after["open_new"] and
         after["new_debit"] - before["new_debit"] == sdk.calls * 12, "Fixture settlement")
    (out / "plan.json").write_bytes(canonical(study))
    score = native.score(native.ROOT, out, allow_fixture=True)
    report = score["diagnostics"]
    need(report["completed"] == 4 and score["common_scored_cases"] == 2, "Incomplete scoring")
    for row in report["runs"]:
        c, arm = row["case"], row["arm"]
        extra = int(mode == "direct" and arm == "native_cdea" and c == SAMPLE[17])
        need(row["status"] == "accept" and row["automatic_reads"] == extra
             and row["tools"] == (3 if c == SAMPLE[17] else 10) + extra
             and row["model_accounting"]["total_tokens"] == len(saved[c]) * 12, "Read or usage drift")
        need(("gap_lifecycle_version" in row) == (arm == "native_cdea")
             and ("supplement_version" in row) == (arm == "native_cdea" and mode != "tracking"), "Assignment")
    if mode == "direct":
        mutations(out, study, SAMPLE[17])
    print(mode, dict(pairs=score["common_scored_cases"], mock_calls=sdk.calls,
                     synthetic_tokens=after["new_debit"]-before["new_debit"],
                     supplements=report["arms"]["native_cdea"]["automatic_reads"], paid=0))


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        run(Path(temp))
