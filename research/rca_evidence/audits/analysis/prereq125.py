"""Stage 125. Paired snapshot probes of existing v3 advice, with no new model actions."""
from collections import Counter
import csv
from hashlib import sha256
import json
import re
from tempfile import TemporaryDirectory

import offers124 as prev
from offers124 import base, require
from evaluation import agent_trajectory, evaluate_trajectory, load_ground_truth, load_process_annotation, prediction_scores

CHAINS = {"coverage": ("coverage", "readiness", "rejection"),
          "route_service": ("route_service", "route_pod", "route_owner"),
          "route_pod": ("route_pod", "route_owner")}
DNS = re.compile(r"\blookup ([\w.-]+) [^\n]{0,120}no such host")


def cohort(rows):
    with (base.STUDY / "exposure_inventory.csv").open(encoding="utf-8") as stream:
        allowed = {r["id"] for r in csv.DictReader(stream) if r["role"] == "development"
                   and r["system"] == "boutique" and r["aligned_replays"].isdigit()
                   and int(r["aligned_replays"]) > 0}
    excluded = {r["case"] for r in rows}
    extra = [f"boutique/admission/{i}" for i in range(1000)]
    cases = base.cohort(rows) + [c for c in extra if c not in excluded and
                                 sha256(c.encode()).hexdigest()[:20] in allowed]
    require(len(set(cases)) == len(cases) == 34, "cohort drift")
    return sorted(cases)


def read(api, tool, args):
    value, source = base.probe(api, tool, args)
    require(source in ("content", "empty"), "unavailable snapshot")
    return tool, args, value, None


def listing(api, kind, **opts):
    return read(api, "GetResources", dict(resource_type=kind, namespace="boutique", **opts))


def frame(case, steps):
    return base.replay(case, steps)[0].records[-1]


def goal(rec):
    if rec["reason"] != "offer":
        return rec["reason"]
    item, = rec["packet"]["goals"]
    return item


def follow(case, api, start, chain):
    """Stop on the first non-consecutive suggestion. No oracle continuation."""
    extra = []
    for expected in CHAINS[chain]:
        rec = frame(case, start + extra)
        if goal(rec) != expected:
            break
        c = rec["packet"]["check"]
        extra.append(read(api, c["tool"], c["arguments"]))
    return extra


def table(step):
    return [line.split() for line in step[2].splitlines()[1:] if line.strip()]


def deficits(step):
    return [r[0] for r in table(step) if int(r[1].split("/")[0]) < int(r[1].split("/")[1])]


def inventory(api, services):
    # Separate post-hoc control. Neither extra receipt feeds back into follow().
    pods = listing(api, "pods", show_labels=True)
    deps = listing(api, "deployments")
    labels = [set(r[-1].split(",")) for r in table(pods)]
    selectors = {r[-1] for r in table(services) if "=" in r[-1]}
    absent = [s for s in selectors if not any(set(s.split(",")) <= x for x in labels)]
    return dict(selectors=len(selectors), unmatched=len(absent), shortfalls=len(deficits(deps)))


def alter(steps, rename):
    if not rename:
        result = []
        for t, a, raw, e in steps:
            if t == "GetResources":
                lines = raw.splitlines()
                raw = "\n".join(lines[:1] + lines[:0:-1]) + ("\n" if raw.endswith("\n") else "")
            result.append((t, a, raw, e))
        return result
    # Rename the workload stem consistently, keeping generated suffixes and registered callers.
    names = {r[0] for step in steps if step[0] == "GetResources" and
             step[1]["resource_type"] in ("services", "deployments") for r in table(step)}
    names -= {a.get("service_name") for t, a, _, _ in steps if t == "GetErrorLogs"}
    require(bool(names), "no identifiers")
    pattern = re.compile(r"(?<![\w-])(?:" + "|".join(sorted(map(re.escape, names))) + r")(?=-|\b)")
    def replace(s):
        return pattern.sub(lambda m: "zz-" + m[0], s)
    return [(t, {k: replace(v) if k == "name" else v for k, v in a.items()}, replace(raw), e)
            for t, a, raw, e in steps]


def controls(case, prefix, extra, chain):
    """Perturb only captured text in memory. Compare check arguments as well as goals."""
    steps = prefix + extra
    result = {}
    for label, rename in (("reverse", False), ("rename", True)):
        edited = alter(steps, rename)
        same = []
        for i, (t, a, _, _) in enumerate(edited[len(prefix):]):
            r = frame(case, edited[:len(prefix)+i])
            c = (r["packet"] or {}).get("check", {})
            same.append(goal(r) == CHAINS[chain][i] and (c.get("tool"), c.get("arguments")) == (t, a))
        result[label] = same + [goal(frame(case, edited)) == goal(frame(case, steps))]
    result["drop_parent_next"] = []
    result["drop_field_next"] = []
    for i in range(1, len(extra)):
        # Withhold the immediately preceding response but retain its action slot.
        t, a, _, _ = extra[i-1]
        r = frame(case, prefix + extra[:i-1] + [(t, a, "", None)])
        result["drop_parent_next"].append(goal(r))
        value = extra[i-1][2]
        field = {"coverage": "NAME", "readiness": "NewReplicaSet:",
                 "route_service": "Endpoints:", "route_pod": "Controlled By:"}[CHAINS[chain][i-1]]
        if field == "NAME":
            reduced = "\n".join(s for s in value.splitlines() if s.split()[0] not in deficits(extra[i-1]))
        else:
            reduced = "\n".join(s for s in value.splitlines() if not s.startswith(field))
        require(len(reduced.splitlines()) < len(value.splitlines()), "missing parent field")
        result["drop_field_next"].append(goal(frame(case, prefix + extra[:i-1] + [(t, a, reduced, None)])))
    return result


def plan(rows):
    real, dev = [], []
    for r in rows:
        if r["arm"] != "native_cdea":
            continue
        for rec in r["advice"]:
            chain = goal(rec)
            if chain not in CHAINS:
                continue
            case, n = r["case"], rec["request"]
            api = base.KubernetesTools(str(base.ROOT / "benchmark" / case))
            prefix = prev.steps_before(r, api, n)
            require(frame(case, prefix)["packet"] == rec["packet"], "historical advice")
            end = prev.steps_before(r, api, len(r["steps"]))
            require(r["steps"][-1]["action_type"] == "submit", "suffix boundary")
            extra = follow(case, api, prefix, chain)
            require(extra, "empty treatment")
            real.append((r, n, chain, prefix, extra, end[n-1:]))
    for case in cohort(rows):
        api = base.KubernetesTools(str(base.ROOT / "benchmark" / case))
        pods = listing(api, "pods", output_wide=True)
        svc = listing(api, "services", output_wide=True)
        prefix = [pods, read(api, "GetAlerts", {})]
        extra = follow(case, api, prefix, "coverage")
        routes, sources = [], Counter()
        for caller in sorted(api.log_services):
            args = dict(namespace="boutique", service_name=caller)
            raw, source = base.probe(api, "GetErrorLogs", args)
            sources[source] += 1
            if source == "content" and DNS.search(raw):
                start = [pods, svc, ("GetErrorLogs", args, raw, None)]
                routes.append((start, follow(case, api, start, "route_service")))
        dev.append((case, prefix, extra, routes, sources, svc))
    return real, dev


def score(case, steps):
    """Post-hoc join only. Mirror the automatic milestone and JRA checks in paired119_score."""
    folder = base.ROOT / "process-label" / case
    ann = load_process_annotation(folder.parent, folder.name)
    label = load_ground_truth(folder.parent, folder.name)
    calls = [dict(step_id=i, action_type="tool", action_name=t, action_input=a, observation=v, error=e)
             for i, (t, a, v, e) in enumerate(steps, 1) if t != "SelectSymptom"]
    ev = evaluate_trajectory(ann, agent_trajectory(dict(steps=calls)))
    ms = sorted(set(ev.established_ids) - set(ev.manual_review_milestones))
    other, axes, contradicted = set(), set(), set()
    for candidate, _ in base.replay(case, steps)[0].ledger.evaluated:
        cause, sep, obj = candidate.identity.partition("@")
        supported = {k for k in "BMLX" if candidate.conditions.get(k) == "supported"}
        if sep and prediction_scores([dict(root_cause=cause, fault_object=obj)], label)["JRA"]:
            axes.add("".join(k for k in "BMLX" if k in supported))
        elif set("BM") <= supported:
            other.add(candidate.identity)
            if candidate.conditions.get("X") == "refuted":
                contradicted.add(candidate.identity)
    return dict(ms=ms, gold=sorted(axes - {""}), other_bm=len(other), other_x_refuted=len(contradicted))


def test(case, prefix, extra, chain):
    steps = prefix + extra
    rec = frame(case, steps)
    out = dict(first=goal(frame(case, prefix)), reads=len(extra), next=goal(rec),
               states=[score(case, steps[:i]) for i in range(len(prefix), len(steps)+1)])
    if extra:
        out["controls"] = controls(case, prefix, extra, chain)
        if chain == "coverage":
            out["shortfalls"] = len(deficits(extra[0]))
        else:
            log, = [x for x in prefix if x[0] == "GetErrorLogs"]
            host, = set(DNS.findall(log[2]))
            api = base.KubernetesTools(str(base.ROOT / "benchmark" / case))
            dep = read(api, "GetServiceDependencies", dict(service_name=log[1]["service_name"]))
            out["host_in_graph"] = bool(re.search(r"(?<![\w-])"+re.escape(host)+r"(?![\w-])", dep[2]))
            out["comparison"] = (rec["packet"] or {}).get("limit")
            # Exploratory one-read alternatives, selected only by visible log roles.
            reg = base.replay(case, prefix)[0].registry
            roles = {"caller": log[1]["service_name"], "queried_host": host}
            out["yaml"] = {}
            for role, app in roles.items():
                check = read(api, "GetAppYAML", dict(app_name=app))
                require(prev.canonical(*check[:2], reg, "boutique"), "invalid alternative")
                path = prefix + [check]
                out["yaml"][role] = dict(score=score(case, path), next=goal(frame(case, path)))
            folder = base.ROOT / "process-label" / case
            obj = load_ground_truth(folder.parent, folder.name)["fault_object"]
            out["gold_role"] = [k for k, v in roles.items() if "app/" + v == obj]
    return out


def historical(item):
    r, n, chain, prefix, extra, suffix = item
    case = r["case"]
    out = test(case, prefix, extra, chain)
    reg = base.replay(case, prefix)[0].registry
    def key(step):
        return prev.canonical(*step[:2], reg, "boutique")
    native = [(n+i, step) for i, step in enumerate(suffix) if step[0] != "SelectSymptom"]
    require(native and all(key(x) for x in extra), "actions")
    original = score(case, prefix + suffix)
    require(original["ms"] == sorted(r["steps"][-1]["score"]["all"]), "end milestones")
    if chain == "coverage":
        def fields(x):
            return [r[:4] for r in table(x)]
        out["same_display"] = [i for i, step in native if step[0] == extra[0][0]
                               and all(step[1].get(k) == v for k, v in extra[0][1].items())
                               and fields(step) == fields(extra[0])]
    out.update(case=case, repeat=r["round"], request=n, original=original,
               matches=[[i for i, step in native if key(step) == key(x)] for x in extra],
               different_first=key(native[0][1]) != key(extra[0]), horizons=[])
    for k in sorted({1, len(extra)}):
        i = native[k-1][0] if k <= len(native) else None
        out["horizons"].append(dict(k=k, native=score(case, prefix+suffix[:i-n+1]) if i else None,
                                    inserted=score(case, prefix + extra[:k] + suffix)))
    return out


def development(item):
    case, prefix, extra, routes, sources, svc = item
    api = base.KubernetesTools(str(base.ROOT / "benchmark" / case))
    label_path = base.ROOT / "process-label" / case
    cause = load_ground_truth(label_path.parent, label_path.name)["root_cause"]
    c = test(case, prefix, extra, "coverage")
    c["swapped_first"] = goal(frame(case, prefix[::-1]))
    return dict(case=case, mechanism=cause, coverage=c, inventory=inventory(api, svc), log_sources=sources,
                routes=[test(case, start, tail, "route_service") for start, tail in routes])


def topology(case):
    # One conservative source group per identical bundle of dependency views.
    api = base.KubernetesTools(str(base.ROOT / "benchmark" / case))
    records = [[s, read(api, "GetServiceDependencies", dict(service_name=s))[2]]
               for s in sorted(api.log_services)]
    return sha256(json.dumps(records).encode()).hexdigest()


def main():
    with TemporaryDirectory() as tmp:
        prev.restore_helpers(tmp)
        rows = base.records()
        base.review(rows)
        real, dev = plan(rows)
        history = list(map(historical, real))
        cases = list(map(development, dev))
        require(len(history) == 7 and len({(r["case"], r["repeat"]) for r in history}) == 3, "positions")
        # Keep repeated requests nested. Mechanisms are descriptive strata only.
        chains = history + [c["coverage"] for c in cases] + [r for c in cases for r in c["routes"]]
        probes = [x for x in chains if x["reads"]]
        distinct = {x["case"] for x in history + cases}
        groups = Counter(topology(case) for case in sorted(distinct))
        summary = dict(topology_groups=groups, positions=len(history), changed_first=sum(x["different_first"] for x in history),
                       end_ms_changed=sum(x["original"]["ms"] != x["horizons"][-1]["inserted"]["ms"]
                                          for x in history),
                       control_paths=len(probes),
                       reverse_stable=sum(all(x["controls"]["reverse"]) for x in probes),
                       rename_stable=sum(all(x["controls"]["rename"]) for x in probes),
                       field_tests=sum(len(x["controls"]["drop_field_next"]) for x in probes),
                       dev_lengths=Counter(x["coverage"]["reads"] for x in cases),
                       dev_mechanisms=Counter(x["mechanism"] for x in cases),
                       log_sources=sum((x["log_sources"] for x in cases), Counter()),
                       dev_routes=sum(len(x["routes"]) for x in cases))
        print(json.dumps(dict(summary=summary, history=history, development=cases), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
