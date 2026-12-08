"""Model budget and response journal for the research runtime.

Migrated from the frozen v2.10 budget_model.py (sha256
18373c41a84020f4ec8f60dbc5e0b5fd3c76bb9ce852d8d2698fdb15938fe6ae).
Keep request, journal, and failure semantics unchanged during extraction.
"""
import json
import os

from openai import APIConnectionError, APIStatusError
from ledger import sha
from diagnostic_progress import current_mode, assess, diagnostic_prompt, guidance, current_recovery_offer

# Frozen defaults, not endpoint or credential configuration.
MODEL = "qwen3.8-flash"
TEMPERATURE = 0.6
MAX_OUTPUT_TOKENS = 550


def as_action(name, data):
    encoded = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    return f"Action: {name}\nAction Input: {encoded}"


class BudgetModel:
    def __init__(self, sdk, state, journal, control=None):
        self.sdk, self.state, self.control = sdk, state, control
        self.journal = journal
        self.records = []
        self._progress_history_position = None
        from semantic_shadow import bind_model
        bind_model(self)

    def append(self, data):
        with self.journal.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(data, ensure_ascii=False) + "\n")
        self.records.append(data)

    def generate(self, prompt):
        if not len(self.records) < self.state.max_steps:
            raise ValueError("Model budget exhausted")
        recovery = None
        mode = current_mode()
        history = getattr(self.state, "history", None)
        if (mode != "off" and not self.control and isinstance(history, list)
                and diagnostic_prompt(prompt) and self._progress_history_position != len(history)):
            self._progress_history_position = len(history)
            event = assess(history)
            if event is not None:
                recovery = {"mode": mode, "reason": event["reason"], "attempts": event["attempts"],
                            "history_position": len(history)}
                if mode == "planned_guidance":
                    offer = current_recovery_offer(self.state)
                    recovery["planner_status"] = offer["status"]
                    recovery["eligible_reads"] = offer["eligible"]
                    prompt = guidance(prompt, event, offer)
                elif mode == "guidance":
                    prompt = guidance(prompt, event)
        parameters = dict(model=MODEL, messages=[{"role": "user", "content": prompt}],
                          temperature=TEMPERATURE, max_completion_tokens=MAX_OUTPUT_TOKENS,
                          extra_body={"enable_thinking": False})
        if self.control:
            parameters["response_format"] = {"type": "json_object"}
        data = {"round": len(self.records) + 1, "prompt_sha256": sha(prompt.encode())}
        if recovery is not None:
            data["progress_recovery"] = recovery
        # Raw prompts are sensitive. Explicitly opt in only for a private
        # experiment output directory; never upload this journal in plaintext.
        if os.environ.get("RCA_CAPTURE_MODEL_PROMPTS") == "1":
            data["prompt"] = prompt
        try:
            response = self.sdk.chat.completions.create(**parameters)
        except APIStatusError as exc:
            data.update(status="api_rejected", http_status=exc.status_code)
        except APIConnectionError as exc:
            data.update(status="unknown_dispatch", cause=type(exc.__cause__).__name__)
        except Exception as exc:
            data.update(status="run_failure", error_type=type(exc).__name__)
        else:
            choice = response.choices[0] if response.choices else None
            text = choice.message.content if choice else None
            usage = response.usage.model_dump(mode="json") if response.usage else None
            data.update(status="received", text=text, response_id=response.id, usage=usage, model=response.model,
                        finish_reason=choice.finish_reason if choice else None)
        self.append(data)
        if data["status"] != "received":
            if self.control:
                return {"text": as_action("PilotFailure", {"reason": data["status"]})}
            self.state.finished = True
            self.state.stop_reason = "run_failure"
            return {"text": ""}
        if self.control:
            try:
                structured = json.loads(text) if data["finish_reason"] == "stop" else None
            except (TypeError, json.JSONDecodeError):
                structured = None
            if not isinstance(structured, dict):
                text = as_action("PilotMalformed", {})
            elif self.control.offers:
                legal = structured.get("action") == "investigate" and isinstance(structured.get("question"), str)
                text = as_action("PilotInvestigate" if legal else "PilotMalformed", structured)
            else:
                text = as_action("PilotProposal", structured)
        usage = data.get("usage") or {}
        return {"text": text or "", "input_tokens": usage.get("prompt_tokens"),
                "output_tokens": usage.get("completion_tokens")}

    def request_semantic(self, prompt, packet_id, output_tokens):
        """Charge one isolated comparative request to the existing journal.

        Shadow failures are recorded, but do not mutate the native Agent state.
        The caller validates the JSON and owns the per-packet retry policy.
        """
        if len(self.records) >= self.state.max_steps:
            raise ValueError("Model budget exhausted")
        if self.control or type(output_tokens) is not int or output_tokens <= 0:
            raise ValueError("Invalid semantic review model or token limit")
        parameters = dict(model=MODEL, messages=[{"role": "user", "content": prompt}],
                          temperature=TEMPERATURE, max_completion_tokens=output_tokens,
                          extra_body={"enable_thinking": False},
                          response_format={"type": "json_object"})
        data = {"round": len(self.records) + 1, "prompt_sha256": sha(prompt.encode()),
                "request_kind": "performance_semantic_shadow", "packet_id": packet_id}
        if os.environ.get("RCA_CAPTURE_MODEL_PROMPTS") == "1":
            data["prompt"] = prompt
        try:
            response = self.sdk.chat.completions.create(**parameters)
            choice = response.choices[0] if response.choices else None
            usage = response.usage.model_dump(mode="json") if response.usage else None
            data.update(status="received", text=choice.message.content if choice else None,
                        response_id=response.id, usage=usage, model=response.model,
                        finish_reason=choice.finish_reason if choice else None)
        except APIStatusError as exc:
            data.update(status="api_rejected", http_status=exc.status_code)
        except APIConnectionError as exc:
            data.update(status="unknown_dispatch", cause=type(exc.__cause__).__name__)
        except Exception as exc:
            data.update(status="run_failure", error_type=type(exc).__name__)
        self.append(data)
        return data
