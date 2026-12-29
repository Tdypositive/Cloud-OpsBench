"""Freeze two development studies and exercise their native workers offline only."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory

from branch_execution import execute_guarded, native_spec
from branch_ledger import SELECT, REPO, RESERVE, approval, batch_id, canonical, digest, fold, need
from node_event_preflight import Fixture, Memory, read
from replay_priority105 import stage, fixture
from state_online import native, budget

BASE = Path(__file__).resolve().parents[2]
ARMS = ["native_baseline", "native_cdea"]
FAMILIES = ("scheduling", "admission", "startup", "runtime", "service", "infrastructure")
SALT = "CDEA-06.1/119/v1\n"
CAP = 5_000_000


def sample(temp):
    refs = read(BASE / "experiments/results/STATE_GUIDANCE.json")["traces"]
    _, records = stage(temp)
    eligible = {}
    count = 0
    for idx, (rec, ref) in enumerate(zip(records, refs, strict=True), 1):
        need(idx == ref["trace"], "Trace order changed")
        if ref["exact"]:
            need(rec[-1] == "exact_receipt", "Receipt mismatch")
            count += 1
            eligible.setdefault("boutique/" + "/".join(rec[1]), (rec, ref))
    need(count == 136 and len(eligible) == 95, "Changed development frame")
    cases, strata = [], {}
    for family in FAMILIES:
        pool = sorted(c for c in eligible if c.split("/")[1] == family)
        selected = min(pool, key=lambda c: sha256((SALT+c).encode()).digest())
        cases.append(selected)
        strata[family] = dict(size=len(pool), pool_sha256=digest(pool), case=selected)
    # Consult archived answers only after all six selections are fixed.
    answers = {}
    for case in cases:
        rec, ref = eligible[case]
        saved = read(rec[0])["steps"][:rec[2]]
        prefix = fixture.tool_steps(rec) if ref["short"] else saved[:-1]
        answers[case] = [s["raw_model_output"] for s in [*prefix, saved[-1]]]
        need(len(answers[case]) == len(ref["rows"]), "Bad response count")
        strata[rec[1][0]].update(fixture_trace=ref["trace"], shortened=bool(ref["short"]))
    return cases, strata, answers


def schedule(cases):
    """First balanced seed, then first exact within-case reversal in the same case order."""
    first = None
    for seed in range(1190000, 2190000):
        rng = random.Random(seed)
        order = sorted(cases)
        rng.shuffle(order)
        if first and order != first[0]:
            continue
        pairs = []
        for case in order:
            arms = ARMS.copy()
            rng.shuffle(arms)
            pairs.append(arms)
        if not first and pairs.count(ARMS) == 3:
            first = order, pairs, seed
        elif first and pairs == [p[::-1] for p in first[1]]:
            return first[2], seed
    raise ValueError("No crossover schedule")


def prepare(temp, cohort, seed):
    path = temp / f"round-{seed}.json"
    cli = [sys.executable, "-B", native.__file__]
    subprocess.run(cli + ["prepare", "--cohort", str(cohort), "--plan", str(path),
                          "--seed", str(seed), "--ceiling", "40", "--diagnostic-tokens", "4096",
                          "--arms", *ARMS, "--evidence-guidance", "--address-guidance",
                          "--gap-lifecycle", "--supplemental-checks"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(cli + ["preflight", "--plan", str(path)], check=True, stdout=subprocess.DEVNULL)
    study = read(path)
    need(study["code_revision"] == os.environ["GITHUB_SHA"] and study["model"] == budget.MODEL
         and study["temperature"] == 0 and study["qwen"] is False and study["provider_timeout_seconds"] == 180
         and study["settings"]["diagnostic_tokens"] == 4096 and study["arms"] == ARMS
         and all(study[k] is True for k in ("gap_lifecycle", "supplemental_checks", "evidence_guidance",
                                            "address_guidance", "shared_output_protocol"))
         and not any(study.get(k) for k in ("selective_supplement", "state_summary_pair", "decision_gap",
                                           "compare_priorities"))
         and all(not f["asrs"] and f["cdea"] == (a == ARMS[1]) for a,f in study["arm_flags"].items()),
         "Unexpected development profile")
    return study


def crossover(cases, studies):
    first, second = studies
    need(first["plan_id"] != second["plan_id"], "Duplicate plan")
    for study in studies:
        rows = study["assignments"]
        need(sorted(r["case"] for r in rows) == sorted(cases)
             and sum(r["arms"] == ARMS for r in rows) == 3, "Unbalanced or incomplete round")
    for a, b in zip(first["assignments"], second["assignments"], strict=True):
        need(a == dict(b, arms=b["arms"][::-1]), "Not a paired crossover")


def rehearse(temp, number, study, answers):
    limit, seq, slots = native_spec(native, native.ROOT, study)
    need(limit == 40 and len(seq) == len(set(seq)) == 12 and len(slots) == 480, "Bad slots")
    source = study["code_revision"]
    auth = digest(["offline-only", study["plan_id"]])
    pid = batch_id(SELECT, auth, study["plan_id"])
    plan = dict(plan_id=pid, kind="native", phase=f"119.{number}", study=study)
    a = dict(owner=SELECT, repo=REPO, plan=pid, source_commit=source, auth_id=auth,
             calls=len(slots), batch_cap=CAP, reserve=RESERVE, slots=slots, kind="native",
             model=budget.MODEL, timeout=180, study_id=study["plan_id"], plan_document_sha256=digest(plan))
    store = Memory(a)
    env = dict(GITHUB_REF="refs/heads/" + SELECT, GITHUB_REPOSITORY=REPO, GITHUB_RUN_ATTEMPT="1",
               GITHUB_ACTOR_ID="150166460", GITHUB_RUN_ID=f"00119{number}")

    def balance():
        return fold(store.doc, read(store.home / "opening.json"), SELECT, store.doc["opening"])

    before = balance()
    prior = store.doc["events"][:]
    prior_digest = digest(prior)
    replies = [s for c, arm in seq for s in answers[c]]
    sdk = Fixture(replies)
    out = temp / f"mock-{number}"
    result = execute_guarded(store=store, env=env, at=source, approved_digest=approval(a, SELECT, pid),
                             code=native.ROOT, revision=source, plan=plan, output=out,
                             budget=budget, sdk=sdk, native=native)
    after = balance()
    events = store.doc["events"]
    added = events[len(prior):]
    need(digest(events[:len(prior)]) == prior_digest and all(e["plan"] == pid for e in added)
         and [e["kind"] for e in added] == ["claim"] + ["reserve", "settle"]*sdk.calls,
         "Historical mutation or incomplete batch journal")
    need(result["requests"] == sdk.calls == len(replies) and after["open_new"] == before["open_new"]
         and after["new_debit"] - before["new_debit"] == sdk.calls*12, "Mock settlement")
    (out / "plan.json").write_bytes(canonical(study))
    score = native.score(native.ROOT, out, allow_fixture=True)
    report = score["diagnostics"]
    need(report["completed"] == 12 and score["common_scored_cases"] == 6, "Incomplete scoring")
    runs = []
    for row in report["runs"]:
        c, arm = row["case"], row["arm"]
        treatment = arm == ARMS[1]
        need(row["status"] == "accept" and row["model_accounting"]["total_tokens"] == len(answers[c])*12
             and ("gap_lifecycle_version" in row) == treatment and ("supplement_version" in row) == treatment
             and (treatment or not row["automatic_reads"]), "Assignment, acceptance or mock usage drift")
        runs.append(dict(case=c, arm=arm, tools=row["tools"], automatic_reads=row["automatic_reads"]))
    need(sorted((r["case"], r["arm"]) for r in runs) == sorted(seq), "Missing run")
    return dict(round=number, study=study, slots_sha256=digest(slots), request_limit=len(slots),
                batch_cap=CAP, prior_open_tokens=before["open_new"], new_open_tokens=0,
                mock_calls=sdk.calls, synthetic_tokens=sdk.calls*12,
                paired_scores=score["common_scored_cases"], mock_runs=runs)


def main():
    with TemporaryDirectory() as td, redirect_stdout(StringIO()):
        temp = Path(td)
        cases, strata, answers = sample(temp)
        cohort = temp / "cohort.json"
        cohort.write_bytes(canonical(dict(schema=1, purpose="development_only_not_confirmatory_test", cases=cases)))
        studies = [prepare(temp, cohort, seed) for seed in schedule(cases)]
        crossover(cases, studies)
        rounds = [rehearse(temp, i, study, answers) for i, study in enumerate(studies, 1)]
    print(json.dumps(dict(schema=1, status="offline_only_no_authorization", provider_calls=0,
                          source=os.environ["GITHUB_SHA"], salt=SALT, strata=strata, reserve=RESERVE,
                          rounds=rounds), ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
