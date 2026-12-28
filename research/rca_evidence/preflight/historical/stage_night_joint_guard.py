"""Pin inherited executor and scorer bindings in an isolated staging directory.

No workflow is triggered by this module. Run the same tests on these bytes
before any separately approved, single-push release.
"""
from hashlib import sha256
from pathlib import Path
import sys

FROZEN = "4b1a49f1294c86921dd746202783fb6b9a15eadc"
PLAN = "6a51d2fb91d2f0de93189cb6dd002025ec4d93d53a09b2559f707adac0262f94"
BRANCH = "research/rca-evidence-validation-2026-12-14"
PRIOR = "29ffd4eb6ccb46ef153b5e416f6fe45af50dd9aebaa0f7e104aa5106173615a6"
JOURNAL = "night-20261214-0400.json"
WORKFLOW = "joint-four-rca-night-asrs-release.yml"

def fix(text, old, new):
    if text.count(old)!=1:
        raise ValueError("Unexpected ASRS isolation seam")
    return text.replace(old, new)


def isolate_review(text):
    text=fix(text,'plan.get("arms")!=["native_baseline","native_cdea"]',
        '''plan.get("arms")!=["native_cdea","native_cdea_asrs"]
            or plan.get("arm_flags")!={"native_cdea":{"cdea":True,"asrs":False},"native_cdea_asrs":{"cdea":True,"asrs":True}}
            or not plan.get("selective_asrs")
            or plan.get("settings",{}).get("diagnostic_tokens")!=4096
            or plan.get("settings",{}).get("review_tokens")!=16384''')
    text=fix(text,'def allow(p):','def allow(p, arm="native_cdea"):')
    text=fix(text,'p["max_tokens"]!=4096',
        'p["max_tokens"] not in ((4096,16384) if arm=="native_cdea_asrs" else (4096,))')
    text=fix(text,'        self.identity=dict(plan=PLAN,limit=limit,run=run,attempt=attempt)',
        '        self.identity=dict(plan=PLAN,limit=limit,run=run,attempt=attempt)\n'
        '        self._review_fingerprints=set()')
    text=fix(text,'        allow(payload)\n        version,s=self.read()','        version,s=self.read()')
    text=fix(text,'            raise Denied("Retry, inactive arm, or unresolved request")',
        '''            raise Denied("Retry, inactive arm, or unresolved request")
        allow(payload,self.order[i][1])
        if payload["max_tokens"]==16384:
            identity=digest([i,payload["messages"][0]["content"]])
            if identity in self._review_fingerprints:
                raise Denied("Identical review request already attempted")
            self._review_fingerprints.add(identity)''')
    return text


def joint_reporting(text):
    text=fix(text,'ARMS=("native_baseline","native_cdea")','ARMS=("native_cdea","native_cdea_asrs")')
    text=fix(text,'pair["native_cdea"]["official_metrics"]["JRA"]-pair["native_baseline"]',
        'pair["native_cdea_asrs"]["official_metrics"]["JRA"]-pair["native_cdea"]')
    return fix(text,'        elif native_status!="accept":\n            state="native_no_valid_submission"',
        '''        elif native_status!="accept":
            state={"abstain":"asrs_or_native_abstained",
                   "format_incomplete":"format_incomplete_not_wrong_acceptance"}.get(native_status,"native_no_valid_submission")''')


def stage(out):
    out.mkdir(mode=0o700)
    source = Path(__file__).parent
    pins = {
        "route_cdea_live_guard.py": {
            "090682ed711677a07c7eb65609395ad97ef978e8": FROZEN,
            "1bb7ca6c56c7ec546d2f179db7a9b6cc7078082e83968df2e9b591300d6fe0ec": PLAN,
            '["boutique/service/53","boutique/service/54"]':
                '["boutique/admission/12","boutique/admission/41"]',
            "research/rca-cdea-evidence-handles": BRANCH,
            "{PLAN}.json": JOURNAL,
        },
        "night_journal.py": {},
        "night_joint_guard_proof.py": {},
        "joint_review_wire_proof.py": {},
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
        if name == "route_cdea_live_guard.py":
            content = isolate_review(content)
        elif name == "route_cdea_live_reporting.py":
            content = joint_reporting(content)
        elif name == "route_cdea_guard_preflight.py":
            content=fix(content,'        assert row["status"]=="accept" and row["model_accounting"]["status_counts"]=={"received":1}',
                '        assert row["status"]==("abstain" if arm=="native_cdea_asrs" else "accept")\n'
                '        assert row["model_accounting"]["status_counts"]=={"received":1}')
            content=fix(content,'        for arm in ("native_baseline","native_cdea"):','        for arm in ("native_cdea","native_cdea_asrs"):')
        (out / name).write_text(content)
    (out / "night_anchor.py").write_text("PRIOR = " + repr(PRIOR) + "\n")


if __name__ == "__main__":
    stage(Path(sys.argv[1]))
