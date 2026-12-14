"""Pin inherited executor and scorer bindings in an isolated staging directory.

No workflow is triggered by this module. Run the same tests on these bytes
before any separately approved, single-push release.
"""
from hashlib import sha256
from pathlib import Path
import sys

FROZEN = "4b1a49f1294c86921dd746202783fb6b9a15eadc"
PLAN = "d14d697684e3ea16ecb0473774dc0cffcaf88ed97e91bf73e7efddde1b99e2e8"
BRANCH = "research/rca-evidence-validation-2026-12-14"
PRIOR = "c635b11d721cd3440edd3bfbe9907fc427c332883dc1f014260c66c3b1337b11"
JOURNAL = "night-20261214-0400.json"
WORKFLOW = "unseen-component-six-rca-night-cdea-release.yml"


def stage(out):
    out.mkdir(mode=0o700)
    source = Path(__file__).parent
    pins = {
        "route_cdea_live_guard.py": {
            "090682ed711677a07c7eb65609395ad97ef978e8": FROZEN,
            "1bb7ca6c56c7ec546d2f179db7a9b6cc7078082e83968df2e9b591300d6fe0ec": PLAN,
            '["boutique/service/53","boutique/service/54"]':
                '["boutique/infrastructure/3","boutique/infrastructure/38"]',
            "research/rca-cdea-evidence-handles": BRANCH,
            "{PLAN}.json": JOURNAL,
        },
        "night_journal.py": {},
        "night_holdout_guard_proof_b.py": {},
        "night_terminal_history.py": {},
        "route_cdea_guard_preflight.py": {
            "SYNTHETIC_CAP=5_000_000":"SYNTHETIC_CAP=30_000_000",
        },
        "route_cdea_live_reporting.py": {},
        "route_cdea_authorized_live.py": {
            "from route_cdea_live_reporting import summarize":
                "from route_cdea_live_reporting import summarize\n"
                "from night_journal import SharedStore, NightLedger, CAP, END, CLEANUP, FULL_REQUEST, START_ROOM, room\n"
                "from night_anchor import PRIOR",
            "LIMIT = 5_000_000": "LIMIT = CAP",
            "rca-cdea-route-paired-authorized.yml": WORKFLOW,
            'if GitHubCAS(client).read()!=(0,None):\n            raise Denied("An execution claim already exists; do not launch")':
                'SharedStore(GitHubCAS(client), PRIOR).ready()',
            "deadline=time.monotonic()+DEADLINE_SECONDS":
                "room(START_ROOM)\n    deadline=time.monotonic()+min(DEADLINE_SECONDS,END-CLEANUP-time.time())",
            "response=provider.post(ENDPOINT,json=payload)":
                "room(CLEANUP + FULL_REQUEST)\n        response=provider.post(ENDPOINT,json=payload)",
            "if time.monotonic()+310>deadline:\n                break":
                "if time.monotonic()+310>deadline or time.time()+START_ROOM>=END:\n                break",
            "ledger=Ledger(GitHubCAS(github),plan,limit=LIMIT,":
                "ledger=NightLedger(SharedStore(GitHubCAS(github), PRIOR),plan,limit=LIMIT,",
            'if budget["plan_id"]!=PLAN':
                'if (budget["night_total"] != budget["night_prior"] + budget["conservative_tokens"]\n'
                '            or budget["night_total"] > CAP):\n'
                '        raise Denied("Night-wide accounting differs from journal")\n'
                '    if budget["plan_id"]!=PLAN',
        },
    }
    for name, replacements in pins.items():
        content = (source / name).read_text()
        for old, new in replacements.items():
            if content.count(old) != 1:
                raise ValueError("Unexpected pinned source: " + name)
            content = content.replace(old, new)
        if name == "route_cdea_guard_preflight.py":
            if content.count("{PLAN}.json") != 2:
                raise ValueError("Unexpected test fixture shape")
            content = content.replace("{PLAN}.json", JOURNAL)
        if name == "night_journal.py":
            from night_terminal_history import amend_verified_source
            content=amend_verified_source(content)
        (out / name).write_text(content)
    (out / "night_anchor.py").write_text("PRIOR = " + repr(PRIOR) + "\n")


if __name__ == "__main__":
    stage(Path(sys.argv[1]))
