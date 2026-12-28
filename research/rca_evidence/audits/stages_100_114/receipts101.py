"""Only the sealed 100.3 launch. No model SDK or plaintext outputs."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from branch_ledger import SELECT, paths, need
from quiet_native79_score import check_run, unpack
from survey101 import REPO, fixture, observe, commitment, grade, stats, encode


def collect(root):
    repo = Path(os.environ["GITHUB_WORKSPACE"])/"report"
    out = unpack(Path(os.environ["RUNNER_TEMP"])/"native1003.tar.gz",root)
    study,seq,data,account = check_run(out,repo/paths(SELECT),os.environ["PLAN1003"],
                                      os.environ["RUN1003"],phase="100.3")
    need(len(data)==8 and account["bound_complete"]==account["settled"]==59
         and account["held"]==0, "Receipt coverage")
    sessions = []
    for case,arm in seq:
        path,rec,calls,trace,cost = data[case,arm]
        keys = case.split("/")[1:]
        steps = trace["steps"]
        with fixture.metadata_canary(REPO/"benchmark"/case) as guard:
            q = observe(keys,trace["metadata"]["namespace"],steps,fixture.read(path/"advice.json"))
        need(not guard["label_read_attempts"],"Label access during probe")
        sessions.append((keys,"A" if arm=="native_baseline" else "B",steps,q))
    frozen = commitment([q for _,_,_,q in sessions])
    rows = [dict(family=case[0],case=case[1],arm=arm,**grade(case,steps,q))
            for case,arm,steps,q in sessions]
    return dict(frozen=frozen,account=account,rows=rows,stats=stats(rows))


if __name__=="__main__":
    with TemporaryDirectory() as tmp,redirect_stdout(StringIO()):
        report = collect(Path(tmp))
    for row in report.pop("rows"):
        print("TRACE101",encode(row))
    print("AUDIT101",encode(report))
