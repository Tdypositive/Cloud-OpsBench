"""Remove explanatory prose from the numbered-review prompt."""


EXTENDED_REASON = "Optional reason is brief; describe the gap without reassigning support in prose. "
COMPACT_REASON = "Omit the reason field and explanatory prose. "


def compact_review_prompt(prompt):
    instructions, separator, context = prompt.partition("\n{")
    if not separator or instructions.count(EXTENDED_REASON) != 1:
        raise ValueError("Expected an unmodified numbered review prompt")
    return instructions.replace(EXTENDED_REASON, COMPACT_REASON, 1) + separator + context
