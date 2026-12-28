"""Bound recorded source inspection to native app and exact listed paths.

File presence or complete coverage of a *displayed* listing is not proof of
complete deployed code, path execution, or absence of a code defect. Do not
read files directly here; all inputs are tool observations or attempts.
"""
from pathlib import PurePosixPath
import re
from observation_helpers import decode_log, response_status


def listed_paths(raw, app):
    if not isinstance(raw,str) or not isinstance(app,str) or not app:
        return None
    data=decode_log(raw)
    if (not isinstance(data,dict) or data.get("service")!=app
            or data.get("root")!="code/"+app or not isinstance(data.get("files"),list)
            or not data["files"]):
        return None
    paths=[]
    for entry in data["files"]:
        path=entry.get("path") if isinstance(entry,dict) else None
        if (not isinstance(path,str) or not path or "\\" in path
                or re.search(r"[\x00-\x1f\x7f]",path)
                or any(part in {"",".",".."} for part in path.split("/"))
                or PurePosixPath(path).is_absolute()):
            return None
        paths.append(path)
    return sorted(paths) if len(set(paths))==len(paths) else None


def source_scope(entries, app):
    """Entries: (reference, tool, args, status, observation).

    A matching observation with a conflicting return cannot be silently
    ignored in favour of another path. Only successful, exact listed reads
    are counted. Return counts/refs, never filenames or source contents.
    """
    rows=[(ref,tool,args,status,raw) for ref,tool,args,status,raw in entries
          if tool in {"ListCodeFiles","GetSourceCode"} and args.get("app_name")==app]
    lists=[(ref,raw) for ref,tool,args,status,raw in rows
           if tool=="ListCodeFiles" and status=="observed"]
    attempts=[r for r in rows if r[1]=="ListCodeFiles"]
    result={"status":"listing_not_requested" if not attempts else "listing_unverified",
            "listing_refs":[],"listed_count":None,"source_refs":[],
            "attempted_count":0,"observed_count":0,"conflict_count":0,
            "scope":"displayed_source_listing_only_not_code_defect_exclusion"}
    if not lists:
        return result
    if len({raw for _,raw in lists})!=1:
        result.update(status="conflicting_listing",listing_refs=sorted(ref for ref,_ in lists))
        return result
    paths=listed_paths(lists[-1][1],app)
    if paths is None:
        return result
    result.update(listing_refs=sorted(ref for ref,_ in lists),listed_count=len(paths))
    # Source observations must have an earlier listing receipt. Native
    # GetSourceCode validates listed paths but independent evidence needs
    # the corresponding actual listing in the recorded trajectory.
    listed=set(paths)
    reads={}
    tried=set()
    listing_positions=[i for i,r in enumerate(rows) if r[1]=="ListCodeFiles"
                       and r[3]=="observed" and r[4]==lists[-1][1]]
    for i,(ref,tool,args,status,raw) in enumerate(rows):
        path=args.get("file_path")
        if (tool!="GetSourceCode" or not isinstance(path,str) or path not in listed
                or not any(j<i for j in listing_positions)):
            continue
        tried.add(path)
        if status=="observed" and isinstance(raw,str) and response_status(raw)=="observed":
            reads.setdefault(path,[]).append((ref,raw))
    conflicts={p for p,v in reads.items() if len({raw for _,raw in v})!=1}
    good=set(reads)-conflicts
    result.update(attempted_count=len(tried),observed_count=len(good),
                  conflict_count=len(conflicts),
                  source_refs=sorted(ref for p in good for ref,_ in reads[p]))
    result["status"]=("conflicting_source" if conflicts else
                      "all_listed_sources_observed" if good==listed else
                      "partial_listed_sources_observed" if good else "listed_no_verified_source")
    return result


def ledger_source_scope(ledger,app):
    rows=[]
    for entry,step in zip(ledger.entries,ledger.steps,strict=True):
        rows.append((entry["step"],entry["tool"],entry["args"],entry["status"],
                     step.observation))
    return source_scope(rows,app)

def semantic_source_checks(ledger, app, anchor):
    """Plan only fresh source reads for comparison, never M/L/X proof."""
    from performance_semantic_review import MAX_FILES
    from asrs_scheduling import check
    scope = ledger_source_scope(ledger, app)
    if scope["status"] == "listing_not_requested":
        return [check("ListCodeFiles", {"app_name": app}, anchor,
                      "A valid listing bounds the displayed source review.",
                      "An unavailable listing leaves the review scope unknown.")]
    if scope["status"] not in {"partial_listed_sources_observed", "listed_no_verified_source"}:
        return []
    if not 0 < scope["listed_count"] <= MAX_FILES:
        return []
    basis = scope["listing_refs"][-1]
    raw = next(step.observation for e, step in zip(ledger.entries, ledger.steps, strict=True)
               if e["step"] == basis)
    paths = listed_paths(raw, app)
    if paths is None:
        return []
    good = {e["args"].get("file_path") for e in ledger.entries if e["step"] in scope["source_refs"]}
    tried = {e["args"].get("file_path") for e in ledger.entries
             if e["tool"] == "GetSourceCode" and e["args"].get("app_name") == app
             and isinstance(e["args"].get("file_path"), str)}
    missing = set(paths) - good
    if missing & tried:
        return []
    return [check("GetSourceCode", {"app_name": app, "file_path": path}, basis,
                  "The exact listed file supplies material for mechanism comparison.",
                  "An unavailable source leaves the comparison scope incomplete.")
            for path in sorted(missing)]
