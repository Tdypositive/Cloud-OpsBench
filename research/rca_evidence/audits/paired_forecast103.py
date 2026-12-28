"""Exploratory comparator. Freeze all historical controls before any score join."""
from contextlib import redirect_stdout, nullcontext
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import prospective103 as f
from dependency103 import replay


def collect():
    sessions, controls = [], []
    base = f.play
    refs = f.fixture.read(f.BASE/"experiments/results/STATE_GUIDANCE.json")["traces"]
    with TemporaryDirectory() as d:
        root = Path(d)
        _, records = f.stage(root)
        with f.engine(f.REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            rules = rt.component.load_rules()
            for rec,ref in zip(records,refs,strict=True):
                steps = []

                def capture(*args,**kwargs):
                    run = base(*args,**kwargs)
                    steps.extend(run[2])
                    return run

                with patch.object(f,"play",capture):
                    items = f.predict(rec,root/str(ref["trace"]),ref)
                for item in items:
                    row,case,ns,prefix,_ = item
                    f.need(prefix == steps[:row["request"]-1], "Prefix drift")
                    sessions.append(item)
                    controls.append(f.trajectory(steps[len(prefix):]))
            digest = f.sha(f.encode([(r,k) for r,_,_,_,k in sessions]))
            probes = [f.probe(s,rt,rules) for s in sessions]
            trials = []
            for probe,later,item in zip(probes,controls,sessions,strict=True):
                row,case,before,reads,states,_ = probe
                ns = item[2]
                n = min(2,len(later),len(reads))
                with f.fixture.metadata_canary(f.REPO/"benchmark/boutique"/case[0]/case[1]) as guard:
                    original = replay(before+later[:n],ns,rt,rules)
                    final = replay(before+later,ns,rt,rules)
                f.need(not guard["label_read_attempts"],"Label access")
                trials.append((n,original,final))
    frozen = f.sha(f.encode([(data,case,reads,states,omitted)
                             for data,case,_,reads,states,omitted in probes]))
    return digest,frozen,probes,controls,trials


def main():
    digest,frozen,probes,controls,trials = collect()
    archived = f.fixture.read(f.BASE/"experiments/results/FORECAST103.json")
    f.need((digest,frozen)==(archived["predictions"],archived["frozen"]), "Reproduction drift")
    old = f.fixture.read(f.BASE/"experiments/results/MISSED_EVIDENCE.json")["rows"]
    from evaluation import (agent_trajectory, evaluate_trajectory, load_ground_truth,
                            load_process_annotation, prediction_scores)
    rows = []
    for probe,later,trial,prior in zip(probes,controls,trials,archived["rows"],strict=True):
        data,case,before,reads,states,omit = probe
        n,original,final = trial
        p = f.REPO/"process-label/boutique"/case[0]
        label = load_ground_truth(p,case[1])
        ann = load_process_annotation(p,case[1])

        def auto(xs):
            result = evaluate_trajectory(ann,agent_trajectory(dict(steps=before+xs)))
            return set(result.established_ids)-set(result.manual_review_milestones)

        def joint(values):
            return any(prediction_scores([dict(fault_object=x.partition("@")[2],
                                               root_cause=x.partition("@")[0])],label)["JRA"] for x in values)

        trace = data["trace"]
        f.need([joint(state) for state in states]==prior["joint"] and
               old[trace-1]["baseline_bm"]==joint(final), "History support drift")
        left,right = auto(later[:n]),auto(reads[:n])
        rows.append(dict(trace=trace,request=data["request"],equal_reads=n,remaining=len(later),
                         gained=len(right-left),lost=len(left-right),history_joint=joint(original),
                         history_final=joint(final),wrong=not old[trace-1]["correct"],
                         new_over_final=len(auto(reads[:2])-auto(later))))
    return rows


if __name__=="__main__":
    with redirect_stdout(StringIO()):
        result=main()
    for r in result:
        print("PAIR103",f.encode(r))
