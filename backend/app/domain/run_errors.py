from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.domain.errors import DomainError, ProviderError, public_message


class RunErrorCode(str, Enum):
    NO_PROVIDER = "no_provider"
    PROVIDER_PAUSED = "provider_paused"
    KEY_REFUSED = "key_refused"
    OUT_OF_CREDIT = "out_of_credit"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    PROVIDER_TIMEOUT = "provider_timeout"
    UNUSABLE_REPLY = "unusable_reply"
    REQUEST_REJECTED = "request_rejected"
    MODEL_REFUSED = "model_refused"
    TIME_LIMIT = "time_limit"
    RUN_LIMIT = "run_limit"
    SPENDING_LIMIT = "spending_limit"
    INTERRUPTED = "interrupted"
    DATABASE_UNAVAILABLE = "database_unavailable"
    UNEXPECTED = "unexpected"

    @classmethod
    def _missing_(cls, value: object) -> "RunErrorCode":
        return cls.UNEXPECTED


_BY_CAUSE = {
    "no_eligible_route": RunErrorCode.NO_PROVIDER,
    "setup_required": RunErrorCode.NO_PROVIDER,
    "provider_paused": RunErrorCode.PROVIDER_PAUSED,
    "provider_auth_error": RunErrorCode.KEY_REFUSED,
    "provider_out_of_credit": RunErrorCode.OUT_OF_CREDIT,
    "provider_timeout": RunErrorCode.PROVIDER_TIMEOUT,
    "provider_empty_response": RunErrorCode.UNUSABLE_REPLY,
    "provider_malformed_response": RunErrorCode.UNUSABLE_REPLY,
    "schema_mismatch": RunErrorCode.UNUSABLE_REPLY,
    "provider_invalid_request": RunErrorCode.REQUEST_REJECTED,
    "version_conflict": RunErrorCode.REQUEST_REJECTED,
    "validation_error": RunErrorCode.REQUEST_REJECTED,
    "query_timeout": RunErrorCode.TIME_LIMIT,
    "not_found": RunErrorCode.REQUEST_REJECTED,
    "security_policy_violation": RunErrorCode.REQUEST_REJECTED,
    "model_refused": RunErrorCode.MODEL_REFUSED,
    "time_limit": RunErrorCode.TIME_LIMIT,
    "budget_exhausted": RunErrorCode.RUN_LIMIT,
    "provider_incomplete": RunErrorCode.RUN_LIMIT,
    "context_too_long": RunErrorCode.RUN_LIMIT,
    "spending_limit": RunErrorCode.SPENDING_LIMIT,
    "persistence_unavailable": RunErrorCode.DATABASE_UNAVAILABLE,
}


@dataclass(frozen=True, slots=True)
class RunError:
    code: RunErrorCode
    message: str

    @classmethod
    def of(cls, exc: BaseException) -> "RunError":
        cause = exc.code if isinstance(exc, DomainError) else ""
        otherwise = RunErrorCode.PROVIDER_UNAVAILABLE if isinstance(exc, ProviderError) else RunErrorCode.UNEXPECTED
        return cls(_BY_CAUSE.get(cause, otherwise), public_message(exc))

    @classmethod
    def read(cls, saved: Mapping[str, Any]) -> "RunError | None":
        message = str(saved.get("error") or "")
        return cls(RunErrorCode(saved.get("error_code")), message) if message else None

    def payload(self) -> dict[str, str]:
        return {"error": self.message, "error_code": self.code.value}
