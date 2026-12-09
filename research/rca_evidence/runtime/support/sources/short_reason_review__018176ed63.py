"""Keep one grounded reason and spell the optional check field explicitly."""

from compact_review import EXTENDED_REASON

ORIGINAL_CHECKS = "Optional checks is a list of up to two objects with tool, arguments, basis_id, supports and challenges. "
SHORT_REASON = ('Include "reason" as one sentence of at most 25 words. If evidence_ids is nonempty, '
                'mention at least one of those IDs in the sentence. ')
EXACT_CHECKS = ('If proposing a check, use the exact key "checks" as a list of up to two objects '
                'with tool, arguments, basis_id, supports and challenges. ')


def short_reason_prompt(prompt):
    instructions, sep, evidence = prompt.partition("\n{")
    if not sep or instructions.count(EXTENDED_REASON) != 1 or instructions.count(ORIGINAL_CHECKS) != 1:
        raise ValueError("Expected the original numbered-review instructions")
    instructions = instructions.replace(EXTENDED_REASON, SHORT_REASON, 1).replace(ORIGINAL_CHECKS, EXACT_CHECKS, 1)
    return instructions + sep + evidence
