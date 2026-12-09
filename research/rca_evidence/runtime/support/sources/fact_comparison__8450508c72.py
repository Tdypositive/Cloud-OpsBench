"""Comparisons on typed values after provenance and normalization checks."""

from operator import eq, gt


def compare_number(left, relation, right):
    return {"eq": eq, "gt": gt}[relation](left, right)
