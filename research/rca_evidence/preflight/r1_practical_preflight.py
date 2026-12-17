"""Exact 29790445 policy preflight for routine concurrency/accidental resets.

Threat model: repository owners/settings administrators are trusted not to
deliberately toggle protection and rewind/reforge evidence between reads.
Protection alone does not establish a user grant, worker identity, or
immutable settings history. No authorizer or network client is installed.

An independent reviewer must receive the complete trusted administrator
read and pin its digest outside a changeable ref. Subsequent Metadata-read
checks need exact rule ID, non-changed normalized update time, exact effective
types and fresh authenticated responses. Never use this to infer missing
bypass actors in the original independent binding.
"""
from datetime import timezone
from urllib.parse import quote

from r1_ruleset_proof import API, BRANCH, REPO, REF, RULES, Read, check, digest, parse_rules
from r1_ruleset_proof_v2 import RULE_ID, NODE, NAME, CREATED, UPDATED, core, instant
from r1_terminal_history import SOURCE, BLOB, ENVELOPE, PREFIX, CARRIED, LIMIT

DETAIL=API+"/rulesets/"+str(RULE_ID)
EFFECTIVE=API+"/rules/branches/"+quote(BRANCH,safe="")+"?per_page=100&page=1"
BRANCH_REF=API+"/git/ref/"+quote("heads/"+BRANCH,safe="/")


def stamp(s):
    return instant(s).astimezone(timezone.utc).isoformat(timespec="microseconds")


def administrator_digest(complete_response):
    """Visible trusted current details only, not verified history or signature."""
    check(type(complete_response) is Read)
    doc=complete_response.at(DETAIL)
    check(type(doc) is dict and doc.get("bypass_actors")==[])
    normalized=core(doc,historical=False)
    return digest(dict(schema="exact_29790445_settings_v1", source_commit=SOURCE, ref=REF,
                       settings=normalized, repo=REPO, node=NODE,
                       activated=stamp(CREATED), last_updated=stamp(UPDATED), types=RULES))


def validate_current(detail, effective, *, admin_response, independently_pinned_digest):
    """No admin token provided to the worker. No policy evidence fallback."""
    original=administrator_digest(admin_response)
    check(type(independently_pinned_digest) is str and original==independently_pinned_digest)
    check(type(detail) is Read and type(effective) is Read)
    obj=detail.at(DETAIL)
    check(type(obj) is dict)
    if "bypass_actors" not in obj:
        # Explicitly distinguishes absent surface data from independently
        # verified bypass list at this same pinned rule version/timestamp.
        obj["bypass_actors"]=admin_response.at(DETAIL)["bypass_actors"]
    check(core(obj,historical=False)==core(admin_response.at(DETAIL),historical=False))
    active=effective.at(EFFECTIVE)
    parse_rules(active,origin=dict(ruleset_source_type="Repository",ruleset_source=REPO,ruleset_id=RULE_ID))
    return original


def read_only_foundations(admin_view, ref_before, ref_after, *, ledger_git_sha, ledger):
    """May run against a live read-only connector; never reports release-ready."""
    import r1_terminal_history as h
    check(type(admin_view) is Read and type(ref_before) is Read and type(ref_after) is Read)
    policy=administrator_digest(admin_view)
    for reading in (ref_before,ref_after):
        doc=reading.at(BRANCH_REF)
        check(type(doc) is dict and doc.get("ref")==REF)
        check(type(doc.get("object")) is dict and doc["object"].get("sha")==SOURCE
              and doc["object"].get("type")=="commit")
    check(h.blob(ledger)==ledger_git_sha==BLOB and h.digest(ledger)==ENVELOPE)
    check(h.digest(ledger["batches"])==PREFIX and len(ledger["batches"])==h.N)
    balance=sum(r["charge"] for b in ledger["batches"] for r in b["rows"])
    check(balance==CARRIED and balance+h.MAXIMUM<=LIMIT)
    return dict(repo=REPO, protected_ref=REF, source=SOURCE, rule_id=RULE_ID, observed_policy_digest=policy,
                historical_ledger=ledger_git_sha, prior_conservative=balance, cap=LIMIT,
                remaining=LIMIT-balance, actual_historical_usage=None,
                checked_effective_rules=False, native_workers=0, ready_for_paid=False, provider_calls=0)
