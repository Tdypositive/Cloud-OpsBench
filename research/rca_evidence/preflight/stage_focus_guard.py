"""Stage the pinned four-arm guard, with a fresh plan ledger."""
from pathlib import Path
import sys

FROZEN = "c948df53bb29b5d779a59259ce2ca8e0a9124c04"
PLAN = "249fa654cb4ead07b9f3686c912f02cf995052cca7ed3f19e16f86bb45adda64"


def stage(out):
    out.mkdir(mode=0o700)
    source = Path(__file__).parent
    pins = {
        "route_cdea_live_guard.py": {
            "090682ed711677a07c7eb65609395ad97ef978e8": FROZEN,
            "1bb7ca6c56c7ec546d2f179db7a9b6cc7078082e83968df2e9b591300d6fe0ec": PLAN,
            '["boutique/service/53","boutique/service/54"]':
                '["boutique/performance/24","boutique/service/53"]',
        },
        "focus_empty_start.py": {},
        "route_cdea_guard_preflight.py": {},
        "route_cdea_live_reporting.py": {},
        "route_cdea_authorized_live.py": {
            "from route_cdea_live_reporting import summarize":
                "from route_cdea_live_reporting import summarize\nfrom focus_empty_start import GitHubCAS",
            "rca-cdea-route-paired-authorized.yml": "rca-cdea-focus-paired-authorized.yml",
        },
    }
    for name, substitutions in pins.items():
        content = (source / name).read_text()
        for old, new in substitutions.items():
            if content.count(old) != 1:
                raise ValueError("Unexpected guard revision")
            content = content.replace(old, new)
        (out / name).write_text(content)


if __name__ == "__main__":
    stage(Path(sys.argv[1]))
