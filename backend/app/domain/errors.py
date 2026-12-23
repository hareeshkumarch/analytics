from dataclasses import dataclass, field

from app.domain.limits import PUBLIC_ERROR_CHARS


@dataclass(frozen=True, slots=True)
class ErrorEnvelope:
    code: str
    message: str
    request_id: str
    retryable: bool = False
    field_errors: dict[str, str] = field(default_factory=dict)
    remediation: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "request_id": self.request_id,
            "retryable": self.retryable,
            "field_errors": dict(self.field_errors),
            "remediation": self.remediation,
        }


class DomainError(Exception):
    code: str = "domain_error"
    retryable: bool = False
    http_status: int = 400

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        retryable: bool | None = None,
        field_errors: dict[str, str] | None = None,
        remediation: str | None = None,
        failed_fields: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        if retryable is not None:
            self.retryable = retryable
        self.field_errors = field_errors or {}
        self.remediation = remediation
        self.failed_fields = tuple(dict.fromkeys(failed_fields))

    def to_envelope(self, request_id: str) -> ErrorEnvelope:
        return ErrorEnvelope(
            code=self.code,
            message=str(self),
            request_id=request_id,
            retryable=self.retryable,
            field_errors=self.field_errors,
            remediation=self.remediation,
        )


def public_message(exc: BaseException) -> str:
    if isinstance(exc, DomainError):
        return str(exc)[:PUBLIC_ERROR_CHARS]
    return f"The step failed with an unexpected {exc.__class__.__name__}; details are in the server log."


class ValidationError(DomainError):
    code = "validation_error"
    http_status = 422


class LimitExceededError(DomainError):
    code = "limit_exceeded"
    http_status = 413


class SecurityPolicyError(DomainError):
    code = "security_policy_violation"
    http_status = 403


class PersistenceUnavailableError(DomainError):
    code = "persistence_unavailable"
    retryable = True
    http_status = 503


class ConnectorError(DomainError):
    code = "connector_error"
    http_status = 502


class TransactionLostError(ConnectorError):
    code = "transaction_lost"
    retryable = True


class QueryValidationError(DomainError):
    code = "query_validation_error"
    http_status = 400


class JoinFanoutError(QueryValidationError):
    code = "join_fanout"


class QueryTimeoutError(DomainError):
    code = "query_timeout"


class CardRefusedError(DomainError):
    code = "card_refused"
    http_status = 409


class BudgetExhaustedError(DomainError):
    code = "budget_exhausted"
    http_status = 429


class TimeLimitError(BudgetExhaustedError):
    code = "time_limit"


class SpendingLimitError(BudgetExhaustedError):
    code = "spending_limit"


class ServicePausedError(DomainError):
    code = "service_paused"
    http_status = 503
    retryable = True


class IdempotencyKeyTaken(Exception):
    pass


class ClarificationRequired(Exception):
    def __init__(self, prompt: str) -> None:
        super().__init__(prompt)
        self.prompt = prompt


class ProviderError(DomainError):
    code = "provider_error"
    http_status = 502
    # Seconds the provider asked us to wait before trying again, when it said.
    retry_after: float | None = None
    # (input, output) tokens the provider reported for a reply it then cut off. The call failed, but it was billed.
    billed_tokens: tuple[int, int] | None = None
    # The key or the account was turned away, so the provider's other models would be too.
    whole_account: bool = False


class CircuitOpenError(ProviderError):
    code = "circuit_open"
    retryable = True
    http_status = 503


class ProviderBusyError(ProviderError):
    """Every eligible model's provider was already at its concurrency limit, so no call was made."""

    code = "provider_busy"
    retryable = True
    http_status = 503


class VersionConflictError(DomainError):
    code = "version_conflict"
    http_status = 409


class WriteConflictError(DomainError):
    code = "write_conflict"
    retryable = True
    http_status = 409


class NotFoundError(DomainError):
    code = "not_found"
    http_status = 404
