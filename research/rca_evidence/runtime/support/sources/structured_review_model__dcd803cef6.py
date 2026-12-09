"""Use provider JSON mode only for review calls, sharing the Agent's journal and budget."""

from types import SimpleNamespace

from budget_model import BudgetModel


def structured_review_view(model):
    def create(**parameters):
        parameters["response_format"] = {"type": "json_object"}
        return model.sdk.chat.completions.create(**parameters)

    sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    review = BudgetModel(sdk, model.state, model.journal)
    review.records = model.records
    return review
