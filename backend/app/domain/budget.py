from decimal import Decimal

from app.domain.errors import BudgetExhaustedError, SpendingLimitError


def ensure_within_budget(
    *,
    model_calls: int,
    max_model_calls: int,
    tokens: int,
    max_tokens: int,
    cost_usd: Decimal,
    ceiling_usd: Decimal | None,
    cost_is_unknown: bool,
) -> None:
    if ceiling_usd is not None and cost_is_unknown:
        raise SpendingLimitError(
            "The spending limit only allows models with a known price, and this model has none.",
            remediation="Choose a model with a known price, or remove the spending limit in Settings.",
        )
    if model_calls > max_model_calls:
        raise BudgetExhaustedError(f"The question used all {max_model_calls} model calls one run may make.")
    if tokens > max_tokens:
        raise BudgetExhaustedError(f"The question needs more than the {max_tokens:,} tokens one run may use.")
    if ceiling_usd is not None and cost_usd > ceiling_usd:
        raise SpendingLimitError(f"The question would cost more than the limit of ${ceiling_usd} for one question.")
