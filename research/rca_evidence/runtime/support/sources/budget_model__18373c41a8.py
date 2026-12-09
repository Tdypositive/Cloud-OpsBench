import json
from openai import APIConnectionError, APIStatusError
from run_end_to_end import as_action
from run_paired_evaluation import MODEL, TEMPERATURE, MAX_OUTPUT_TOKENS
from run_pilot import require, sha

class BudgetModel:
    def __init__(self, sdk, state, journal, control=None):
        self.sdk, self.state, self.control = sdk, state, control
        self.journal = journal
        self.records = []

    def append(self, data):
        with self.journal.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(data, ensure_ascii=False) + "\n")
        self.records.append(data)

    def generate(self, prompt):
        require(len(self.records) < self.state.max_steps, "Model budget exhausted")
        parameters = dict(model=MODEL, messages=[{"role": "user", "content": prompt}],
                          temperature=TEMPERATURE, max_completion_tokens=MAX_OUTPUT_TOKENS,
                          extra_body={"enable_thinking": False})
        if self.control:
            parameters["response_format"] = {"type": "json_object"}
        data = {"round": len(self.records) + 1, "prompt_sha256": sha(prompt.encode())}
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
