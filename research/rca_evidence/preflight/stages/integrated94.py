"""Offline paired-worker smoke test. In-memory accounting and archived replies only."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os

from branch_execution import execute_guarded, native_spec
from branch_ledger import SELECT, REPO, RESERVE, approval, batch_id, digest, fold, need, canonical
from cdea_gap_guidance import MARKER, render
from cdea_integrated import POLICY
from node_event_preflight import Memory, Fixture, read
from object_trajectory import stage
from shared_output_protocol import REMINDER
import native_main_experiment as native
import overnight_budget as budget

SOURCE = "a0afc5b762fe4f5abfb609fab4edc6623b34ab1e"
CASES = [
    "boutique/scheduling/145",
    "boutique/scheduling/119",
    "boutique/admission/36",
    "boutique/service/6",
]
TAGS = ["filters", "anti_owner", "coverage", "route_service"]


def panel(temp):
    _, records = stage(temp)
    evidence = read(native.ROOT / "research/rca_evidence/experiments/results/INTEGRATED_GUIDANCE.json")
    saved = {}
    for tag in TAGS:
        for row, rec in zip(evidence["rows"], records, strict=True):
            case = "boutique/" + "/".join(rec[1])
            if row["short"] or row["drift"] or case in saved:
                continue
            if tag not in [event[1] for event in row["v2"]]:
                continue
            if tag == "coverage" and "rejection" not in row["scripted"]:
                continue
            saved[case] = [s["raw_model_output"] for s in read(rec[0])["steps"][: rec[2]]]
            break
    need(list(saved) == CASES, "Unexpected panel")
    return saved


def make_study():
    study = native.make_plan(
        native.ROOT,
        CASES,
        cohort_digest=digest(dict(schema=1, purpose="development_only_not_confirmatory_test", cases=CASES)),
        model=budget.MODEL,
        temperature=0,
        qwen=False,
        seed=20261227,
        provider_timeout_seconds=300,
        settings=dict(models=40, tools=40, diagnostic_tokens=4096, review_tokens=16384),
        selected_arms=["native_baseline", "native_cdea"],
        shared_output_protocol=True,
        evidence_guidance=True,
    )
    need(
        study["code_revision"] == SOURCE and native.frozen_cdea_policy(study, True) == POLICY,
        "Wrong version",
    )
    return study


def check(temp):
    with redirect_stdout(StringIO()):
        saved = panel(temp / "history")
    study = make_study()
    limit, seq, slots = native_spec(native, native.ROOT, study)
    need(limit == 40 and len(seq) == 8 and len(slots) == 320, "Invalid plan")
    auth = digest(["fixture-only", study["plan_id"]])
    pid = batch_id(SELECT, auth, study["plan_id"])
    plan = dict(plan_id=pid, kind="native", phase=94, study=study)
    a = dict(
        owner=SELECT,
        repo=REPO,
        plan=pid,
        source_commit=SOURCE,
        auth_id=auth,
        calls=len(slots),
        batch_cap=5_000_000,
        reserve=RESERVE,
        slots=slots,
        kind="native",
        model=budget.MODEL,
        timeout=300,
        study_id=study["plan_id"],
        plan_document_sha256=digest(plan),
    )
    store = Memory(a)

    def held():
        return fold(store.doc, read(store.home / "opening.json"), SELECT, store.doc["opening"])["open_new"]

    before = held()
    sdk = Fixture([s for case, arm in seq for s in saved[case]])
    env = dict(
        GITHUB_REF="refs/heads/" + SELECT,
        GITHUB_REPOSITORY=REPO,
        GITHUB_RUN_ATTEMPT="1",
        GITHUB_ACTOR_ID="150166460",
        GITHUB_RUN_ID="000094",
    )
    out = temp / "mock"
    result = execute_guarded(
        store=store,
        env=env,
        at=SOURCE,
        approved_digest=approval(a, SELECT, pid),
        code=native.ROOT,
        revision=SOURCE,
        plan=plan,
        output=out,
        budget=budget,
        sdk=sdk,
        native=native,
        dependency_path=os.environ["PYTHONPATH"],
    )
    need(
        before == held() and result["requests"] == sdk.calls == 2 * sum(map(len, saved.values())),
        "Unsettled mock",
    )
    for case, tag in zip(CASES, TAGS, strict=True):
        base, exp = [native.arm_path(out, case, arm) for arm in study["arms"]]
        advice = read(exp / "advice.json")
        packets = {r["request"]: render(r["packet"]) for r in advice if r.get("packet")}
        left, right = [read(p / "trace.json")["steps"] for p in (base, exp)]
        for x, y in zip(left, right, strict=True):
            need(
                x["prompt"].endswith(REMINDER)
                and MARKER not in x["prompt"]
                and y["prompt"] == x["prompt"][: -len(REMINDER)] + packets.get(y["step_id"], "") + REMINDER,
                "Prompt outside treatment",
            )
            need(
                all(x.get(k) == y.get(k) for k in ("action_name", "action_input", "observation", "error")),
                "Different fixed action",
            )
        need(
            any(
                tag in r["packet"].get("goals", [])
                or (tag == "filters" and "minimal_relaxations" in r["packet"])
                for r in advice
                if r.get("packet")
            ),
            "Expected feature missing",
        )
        print(case, len(left), sorted(packets))
    # Replay the post-run checks using the temporary journal, never publish simulated scores.
    from integrated94_score import check_run, summarize

    home = temp / "mock-ledger"
    items = {
        "activation": dict(
            opening_sha256=store.doc["opening"], authorized_plans={pid: dict(approval_sha256=digest(a))}
        ),
        "opening": read(store.home / "opening.json"),
        "journal": store.doc,
        "plans/" + pid: plan,
        "approvals/" + pid: a,
    }
    for name, obj in items.items():
        file = home / (name + ".json")
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(canonical(obj))
    summary = summarize(out, *check_run(out, home, pid, env["GITHUB_RUN_ID"], phase=94))
    need(
        summary["complete"] == 8
        and len(summary["pairs"]) == 4
        and not any("replay_error" in x for x in summary["rows"]),
        "Incomplete scoring rehearsal",
    )
    print(json.dumps(dict(study=study["plan_id"], seq=seq, mock=sdk.calls, paid=0, pairs=4)))


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        check(Path(temp))
