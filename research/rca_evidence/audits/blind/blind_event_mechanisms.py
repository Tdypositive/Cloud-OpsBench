"""Phase 61. Read-only audit of matched choice, citations and pre-read evidence."""
from collections import Counter, defaultdict
import json
from pathlib import Path
from itertools import combinations

from adapters import REPO, engine
from blind_contrast import rebuild
from blind_event_attribution import event_roles, coverage, change
from blind_event_preview import views
from blind_node_review import INSTRUCTION, digest, dump
from branch_ledger import need


def unpack(prompt):
    need(prompt.startswith(INSTRUCTION), "Unexpected comparison protocol")
    return json.loads(prompt[len(INSTRUCTION):])


def source_map(body):
    refs = {}
    for obs in body["observations"]:
        for span in obs["spans"]:
            need(span["id"] not in refs, "Ambiguous span identity")
            refs[span["id"]] = obs["step"]
    return refs


def citation_floor(rows, recover):
    """Optimistic lower bound: one visible citation can recover its entire parent.
    Enumerate all subsets because rebuilding need not be monotone in the inputs.
    """
    usable = [row["step"] for row in rows if any(s["text"].strip() for s in row["spans"])]
    need(len(usable)<=10, "Exhaustive diagnostic restricted to small panels")
    need(len(set(usable))==len(usable), "Ambiguous source")
    valid = []
    for size in range(len(usable)+1):
        for refs in combinations(usable, size):
            if recover(refs):
                valid.append(refs)
    need(not valid or valid[0], "Evidence-free contrast")
    return dict(subsets=2**len(usable), valid=len(valid),
                minimum=len(valid[0]) if valid else None,
                unique=bool(valid and sum(len(v)==len(valid[0]) for v in valid)==1))


def capacity(view):
    floor = view["floor"]
    size = floor["minimum"]
    row = Counter(prefixes=1, subsets=floor["subsets"], valid_subsets=floor["valid"],
                  unique_min=int(floor["unique"]))
    if size is None:
        row["unrecoverable"] += 1
        return row
    row["minimum_"+str(size)] += 1
    for cap in (3,4,5):
        for lines in (0,1,2):
            row[f"cap{cap}_plus{lines}"] += int(size+lines<=cap)
    return row


def pre_read(row, target, project):
    """Use exact observed inputs, without answers or the official judge."""
    reduced, full = map(unpack, row["prompts"])
    need(views(full,row["status"])[0] == reduced, "More than one row changed")
    event = full["observations"][-1]
    roles = event_roles(event,row["status"])
    need(roles is not None, "Unpaired event")
    mappings = [source_map(b) for b in (reduced,full)]
    need(set(mappings[1])-set(mappings[0]) == {roles[0]} and roles[1] in mappings[0],
         "Unexpected withheld span")
    before = dict(full, observations=full["observations"][:-1])
    rows = before["observations"]
    refset = {r["step"] for r in rows}
    need(len(rows)==len(refset) and event["step"] not in refset, "Ambiguous receipt")
    candidates = before["candidates"]
    ids = {p["id"]: p for p in candidates}
    need(len(ids)==len(candidates), "Duplicate candidate id")
    focus = [k for k,p in ids.items() if target and change(p,target)=="same"]
    need(len(focus)<=1, "Duplicate target")
    focus = focus[0] if focus else None
    card = project(before)
    covers = {frozenset(group) for group in card["joint_covers"]} if card else set()
    need(all(g <= ids.keys() and len(g)>1 for g in covers), "Unrepresented cover")
    competing = {k for g in covers if focus in g for k in g if k!=focus}
    same_object = {k for k in competing if change(ids[k],ids[focus])=="mechanism"}
    # Leave out a complete receipt, retaining source order, IDs and candidate list.
    # Reconstructibility concerns this particular validator, not physical necessity.
    memo = {}
    def recover(refs):
        subset = frozenset(refs)
        if subset not in memo:
            sub = project(dict(before, observations=[r for r in rows if r["step"] in subset]))
            found = {frozenset(g) for g in sub["joint_covers"]} if sub else set()
            memo[subset] = bool(covers & found)
        return memo[subset]
    lost = [r["tool"] for r in rows if covers and not recover(refset-{r["step"]})]
    facts = dict(candidates=len(ids), objects=len({p["fault_object"] for p in candidates}),
                 target_available=int(focus is not None), joint=int(bool(covers)),
                 target_in_cover=int(bool(competing)), same_object_rival=int(bool(same_object)),
                 vulnerable=int(bool(lost)), pre_receipts=len(rows), lost=len(lost))
    return dict(floor=citation_floor(rows,recover), facts=facts, lost=lost, covers=covers, ids=ids, competing=competing, target=focus,
                event=event, roles=roles, maps=mappings, recover=recover, refs=refset)


def annotate(view, arm, choice, citations):
    """A cited receipt is an upper bound on what the cited spans actually contain."""
    refs = set(citations)
    mapping = view["maps"][arm]
    need(refs and refs <= mapping.keys() and len(refs)==len(citations), "Invalid citation")
    need(choice == view["ids"].get(choice["id"]), "Unmatched candidate")
    selected = {mapping[k] for k in refs} & view["refs"]
    kind = coverage(view["roles"],refs,view["event"])
    picked = choice["id"]
    role = ("target" if picked==view["target"] else
            "co_member" if picked in view["competing"] else "other")
    return dict(kind=kind, role=role, picked=choice, citations=refs,
                recovered=bool(view["covers"] and view["recover"](selected)))


def diagnose(cells):
    """Rows are rounds, columns are reduced/full. Preserve both kinds of ties."""
    states = []
    for left,right in cells:
        states.append(("both_right" if left else "both_wrong") if left==right else
                      "gain" if right else "loss")
    if states == ["gain","gain"]:
        group = "repeated_gain"
    elif states[0]=="loss":
        group = "initial_loss"
    elif states[0]=="gain":
        group = "other_initial_gain"
    else:
        group = "initial_tie"
    return group, "_to_".join(states)


def prepare(panel, samples, answers, replies, project):
    originals = {digest(s["prompts"][-1]):s for s in samples}
    need(len(originals)==len(samples), "Ambiguous historical source")
    texts = [{r["prompt_sha256"]: r["text"] for r in stream} for stream in replies]
    rows = []
    for row in panel:
        full = unpack(row["prompts"][-1])
        del full["observation_scope"]
        event = full["observations"][-1]
        spans = event["spans"]
        event["spans"] = [dict(id=spans[0]["id"],text="".join(s["text"] for s in spans))]
        source = originals[digest(INSTRUCTION+dump(full))]
        need(row["case"]==source["case"] and row["status"]==source["status"], "Wrong source")
        view = pre_read(row, source["target"], project)
        grid = []
        for i,answer in enumerate(answers):
            pair = []
            for arm,prompt in enumerate(row["prompts"]):
                key = digest(prompt)
                status, choice, _ = answer[key]
                need(status=="selected", "Expected complete selected panel")
                refs = json.loads(texts[i][key])["evidence_ids"]
                pair.append(annotate(view,arm,choice,refs))
            grid.append(pair)
        rows.append((tuple(row["case"]),view,grid))
    return rows


def aggregate(frozen, judge):
    groups, cases = defaultdict(Counter), defaultdict(set)
    patterns = defaultdict(Counter)
    limits = Counter()
    mechanisms = set()
    target_cases = set()
    for case,view,grid in frozen:
        scores = [[bool(judge(case,x["picked"])) for x in pair] for pair in grid]
        name,path = diagnose(scores)
        limits.update(capacity(view))
        if view["target"] is not None:
            target = view["ids"][view["target"]]
            mechanisms.add(target["root_cause"])
            limits["target_scored"] += 1
            if judge(case,target):
                limits["target_hit"] += 1
                target_cases.add(case)
        facts = view["facts"]
        signature = tuple(facts[k] for k in ("joint","target_available","target_in_cover","same_object_rival"))
        patterns["".join(map(str,signature))][name] += 1
        counts = Counter(prefixes=1)
        counts.update(facts)
        counts.update("omit_"+tool for tool in view["lost"])
        counts["path_"+path] += 1
        counts["candidate_count_"+str(facts["candidates"])] += 1
        counts["object_count_"+str(facts["objects"])] += 1
        for i,(left,right) in enumerate(grid):
            prefix = ("first_" if i==0 else "second_")
            counts[prefix+change(left["picked"],right["picked"])] += 1
            counts[prefix+left["role"]+"_to_"+right["role"]] += 1
            if left["citations"]==right["citations"]:
                counts["equal_refs"] += 1
                counts["same_refs_changed_pick"] += int(left["picked"]!=right["picked"])
            counts["switches"] += int(left["picked"]!=right["picked"])
            for a,x in enumerate((left,right)):
                arm = ("reduced_" if not a else "full_")
                counts[arm+x["kind"]] += 1
                counts[arm+"recover"] += int(x["recovered"])
                limits["answers"] += 1
                limits["span_count_"+str(len(x["citations"]))] += 1
                limits["cited_cover_"+("right" if scores[i][a] else "wrong")] += int(x["recovered"])
                limits["cited_event_and_cover"] += int(x["recovered"] and x["kind"] in
                                                     ("both","earlier_only","later_only"))
                counts[arm+"right"] += int(scores[i][a])
                counts[prefix+arm+x["kind"]] += 1
                counts[arm+x["role"]+("_right" if scores[i][a] else "_wrong")] += 1
        for arm,(a,b) in zip(("reduced","full"),zip(*grid),strict=True):
            counts[arm+"_repeat_"+change(a["picked"],b["picked"])] += 1
            counts[arm+"_repeat_identical_refs"] += int(a["citations"]==b["citations"])
        for key in ("all",name):
            groups[key].update(counts)
            cases[key].add(case)
    for name,c in groups.items():
        c["cases"] = len(cases[name])
    limits["target_mechanisms"] = len(mechanisms)
    limits["target_hit_cases"] = len(target_cases)
    return dict(groups=groups, capacity=limits, patterns=patterns,
                gain_loss_case_overlap=len(cases["repeated_gain"] & cases["initial_loss"]))


def audit(folder, panel, answers, replies, judge):
    from tempfile import TemporaryDirectory
    from reconcile_blind import extract
    from blind_review_batch import verified
    with TemporaryDirectory() as tmp:
        extract(folder/"saved.tar.gz", Path(tmp))
        samples = json.loads((Path(tmp)/"views.json").read_bytes())
        verified(samples)
    with engine(REPO) as rt:
        rules = rt.component.load_rules()
        frozen = prepare(panel,samples,answers,replies,lambda b:rebuild(b,rt.component,rules))
    need(len(frozen)==12, "Unexpected panel")
    result = aggregate(frozen,judge)
    for name,counts in result.pop("groups").items():
        print("AUDIT61", name, dump(counts))
    print("AUDIT61 diagnostics",dump(result))
