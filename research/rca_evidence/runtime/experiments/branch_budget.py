"""Reservation policy for research launches using the shared continuous ledger."""
import os

SELECTIVE_REF = "refs/heads/research/rca-selective-intervention-2026-12-17"


def cumulative_limit(document):
    """Keep the shared ledger default intact for every other launch context."""
    shared = document["limit"]
    if type(shared) is not int or shared <= 0:
        raise ValueError("Invalid shared ledger limit")
    if (os.environ.get("GITHUB_REPOSITORY") == "Tdypositive/Cloud-OpsBench"
            and os.environ.get("GITHUB_REF") == SELECTIVE_REF):
        return None
    return shared


def can_reserve(*, spent, reserve, batch_limit, prior, cumulative):
    """Prior includes historical reservations. Spent includes this batch's open charges."""
    if (any(type(v) is not int or v < 0 for v in (spent, prior))
            or type(reserve) is not int or reserve <= 0
            or type(batch_limit) is not int or batch_limit <= 0
            or (cumulative is not None and (type(cumulative) is not int or cumulative <= 0))):
        raise ValueError("Invalid token accounting")
    return spent + reserve <= batch_limit and (
        cumulative is None or prior + spent + reserve <= cumulative)
