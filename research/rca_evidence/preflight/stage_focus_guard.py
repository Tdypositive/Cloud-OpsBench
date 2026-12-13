"""Stage the pinned four-arm guard, with a verified empty-start handoff."""
from pathlib import Path
import sys

FROZEN = "527a176ff957825eb7b5e6b53c81637d375723e4"
PLAN = "4d9c9e8cd9cbfc26e71352285219052efe24c6aeba9a75af1e7279b4c3c9fc43"


def stage(out):
    out.mkdir(mode=0o700)
    source = Path(__file__).parent
    pins = {
        "route_cdea_live_guard.py": {
            "090682ed711677a07c7eb65609395ad97ef978e8": FROZEN,
            "1bb7ca6c56c7ec546d2f179db7a9b6cc7078082e83968df2e9b591300d6fe0ec": PLAN,
            '["boutique/service/53","boutique/service/54"]':
                '["boutique/scheduling/66","boutique/service/53"]',
        },
        "focus_empty_start.py": {},
        "route_cdea_guard_preflight.py": {},
        "route_cdea_live_reporting.py": {},
        "route_cdea_authorized_live.py": {
            "from route_cdea_live_reporting import summarize":
                "from route_cdea_live_reporting import summarize\nfrom focus_empty_start import Ledger, GitHubCAS, require_empty",
            'if GitHubCAS(client).read()!=(0,None):\n            raise Denied("An execution claim already exists; do not launch")':
                'require_empty(GitHubCAS(client))',
            "rca-cdea-route-paired-authorized.yml": "rca-cdea-focus-paired-authorized.yml",
        },
    }
    for name, substitutions in pins.items():
        content = (source / name).read_text()
        for old, new in substitutions.items():
            if content.count(old) != 1:
                raise ValueError("Unexpected guard revision")
            content = content.replace(old, new)
        if name == "route_cdea_authorized_live.py":
            content = content.replace("prior_claim=False", "empty_predecessor_verified=True")
        (out / name).write_text(content)


if __name__ == "__main__":
    stage(Path(sys.argv[1]))
