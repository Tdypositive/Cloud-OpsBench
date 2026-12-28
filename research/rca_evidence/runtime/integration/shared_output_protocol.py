"""Common, opt-in output protocol reminder; no diagnosis-specific content.

Preserve the complete native prompt and terminal machine-readable automatic
receipt JSON. No model call, parser change, or retry is introduced.
"""
REMINDER = ("\n\n## Output format reminder\n"
            "Return exactly one action. Use these literal field names at the start of their lines, "
            "without indentation, renaming or omission:\n"
            "Thought: Brief reasoning based on the current evidence.\n"
            "Action: ToolName\n"
            "Action Input: A valid JSON object.\n"
            "Do not add a second action or trailing text. Follow the existing tool schemas and Submit requirements.")
AUTO_MARKER = "\n\n## Recorded CDEA automatic observations\n"

def add_reminder(prompt, enabled=False):
    if type(enabled) is not bool:
        raise ValueError("Expected boolean shared output protocol setting")
    if not enabled:
        return prompt
    # Automatic receipt JSON must remain the final parseable block.
    if AUTO_MARKER in prompt:
        prefix, tail = prompt.rsplit(AUTO_MARKER, 1)
        return prefix + REMINDER + AUTO_MARKER + tail
    return prompt + REMINDER

def verify_delivery(trace, journal, events, enabled, *, allow_missing=False):
    """Check actual request delivery against native trace; ignore review prompts."""
    numbered={a["model_call"] for e in events for a in e.get("review_attempts",[])
              if type(a.get("model_call")) is int}
    diagnostic=[r for r in journal if r["round"] not in numbered
                and r.get("request_kind")!="performance_semantic_shadow"]
    if enabled and len(diagnostic)!=len(trace["steps"]):
        raise ValueError("Shared output protocol diagnostic journal mismatch")
    if not enabled:
        return
    for step, request in zip(trace["steps"], diagnostic, strict=True):
        prompt=request.get("prompt")
        if prompt is None and allow_missing:
            prompt=step.get("prompt")
        if not isinstance(prompt,str) or prompt!=step.get("prompt") or prompt.count(REMINDER)!=1:
            raise ValueError("Shared output protocol missing or altered")
        if AUTO_MARKER in prompt:
            prefix,_=prompt.rsplit(AUTO_MARKER,1)
            if not prefix.endswith(REMINDER):
                raise ValueError("Shared output protocol displaced receipt block")
        elif not prompt.endswith(REMINDER):
            raise ValueError("Shared output protocol not at prompt boundary")
