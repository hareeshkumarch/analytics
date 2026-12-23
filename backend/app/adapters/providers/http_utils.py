from collections.abc import Iterator
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
import json
import logging
import time
from typing import Any, Callable, Generator

import httpx

from app.adapters.providers.message_format import parse_arguments
from app.domain.errors import ProviderError
from app.domain.limits import LOG_EXCERPT_CHARS

logger = logging.getLogger(__name__)


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        dt = parsedate_to_datetime(value)
        from datetime import datetime, timezone
        delta = (dt - datetime.now(timezone.utc)).total_seconds()
        return max(0.0, delta)
    except Exception:
        return None


_OUT_OF_CREDIT = frozenset(
    {
        "billing_error",
        "enforced_spend_limit_reached",
        "insufficient_quota",
        "credit_balance_exhausted",
        "api_key_spend_limit_exceeded",
        "project_spend_limit_exceeded",
        "exceeded_current_quota_error",
    }
)
_KEY_REFUSED = frozenset({"API_KEY_INVALID"})
_MODEL_REFUSED = frozenset({"model_not_found", "model_permission_blocked_org", "model_permission_blocked_project"})


def _reported_codes(body: Any) -> list[str]:
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict):
        return []
    details = error.get("details")
    sources = [error, *(details if isinstance(details, list) else [details])]
    named = [source.get(name) for source in sources if isinstance(source, dict) for name in ("code", "type", "status", "reason", "error_code")]
    return [value for value in named if isinstance(value, str) and value.isidentifier()]


def _account_error(provider_name: str, codes: list[str], status_code: int | None = None) -> ProviderError | None:
    told = f" (HTTP {status_code})" if status_code else ""
    if status_code == 402 or not _OUT_OF_CREDIT.isdisjoint(codes):
        error = ProviderError(
            f"The {provider_name} account has no credit left or reached its spending limit{told}",
            code="provider_out_of_credit",
            retryable=False,
            remediation="Add credit or raise the limit with the provider, or choose another provider in Settings.",
        )
    elif not _KEY_REFUSED.isdisjoint(codes) or (status_code in (401, 403) and _MODEL_REFUSED.isdisjoint(codes)):
        error = ProviderError(
            f"{provider_name} refused the API key{told}",
            code="provider_auth_error",
            retryable=False,
            remediation="Verify provider API key in Settings.",
        )
    else:
        return None
    error.whole_account = status_code != 403
    return error


def classify_http_error(
    status_code: int, body_text: str, provider_name: str, retry_after: str | None = None
) -> ProviderError:
    logger.warning("%s returned HTTP %s: %s", provider_name, status_code, body_text[:LOG_EXCERPT_CHARS])
    try:
        codes = _reported_codes(json.loads(body_text))
    except ValueError:
        codes = []
    account_error = _account_error(provider_name, codes, status_code)
    if account_error is not None:
        return account_error
    if status_code == 429 or status_code >= 500:
        error = ProviderError(
            f"{provider_name} is getting too many requests right now (HTTP 429)"
            if status_code == 429
            else f"{provider_name} is temporarily unavailable (HTTP {status_code})",
            code="provider_transient_error",
            retryable=True,
        )
        error.retry_after = parse_retry_after(retry_after)
        return error
    if status_code == 413 or "context_length_exceeded" in codes:
        return ProviderError(
            f"The question and the data read for it are too long for the {provider_name} model (HTTP {status_code})",
            code="context_too_long",
            retryable=False,
        )
    return ProviderError(
        f"{provider_name} rejected the request ({', '.join([f'HTTP {status_code}', *codes[:1]])})",
        code="provider_invalid_request",
        retryable=False,
    )


@contextmanager
def _reaching(provider_name: str, timeout_seconds: float) -> Iterator[None]:
    try:
        yield
    except httpx.TimeoutException as exc:
        raise ProviderError(
            f"{provider_name} did not answer within {timeout_seconds:g} seconds", code="provider_timeout", retryable=True
        ) from exc
    except httpx.RequestError as exc:
        logger.warning("The connection to %s failed: %s", provider_name, exc)
        raise ProviderError(f"The connection to {provider_name} failed", code="provider_unreachable", retryable=True) from exc


class _PatientStream(httpx.SyncByteStream):
    """Ends a reply that keeps the line busy without getting anywhere: httpx limits each read, never the whole reply."""

    def __init__(self, stream: httpx.SyncByteStream, seconds: float) -> None:
        self._stream = stream
        self._seconds = seconds
        self.made_progress()

    def made_progress(self) -> None:
        self._until = time.monotonic() + self._seconds

    def __iter__(self) -> Iterator[bytes]:
        for chunk in self._stream:
            if time.monotonic() > self._until:
                raise httpx.ReadTimeout("The reply made no progress in time")
            yield chunk

    def close(self) -> None:
        self._stream.close()


@contextmanager
def _posted(
    url: str,
    body: dict[str, Any],
    headers: dict[str, str],
    timeout_seconds: float,
    transport: httpx.BaseTransport | None,
    provider_name: str,
) -> Iterator[tuple[httpx.Response, _PatientStream]]:
    with (
        _reaching(provider_name, timeout_seconds),
        httpx.Client(timeout=timeout_seconds, transport=transport) as client,
        client.stream("POST", url, json=body, headers=headers) as response,
    ):
        assert isinstance(response.stream, httpx.SyncByteStream)
        response.stream = stream = _PatientStream(response.stream, timeout_seconds)
        if response.status_code >= 400:
            response.read()
            raise classify_http_error(response.status_code, response.text, provider_name, response.headers.get("retry-after"))
        yield response, stream


def post_json(
    url: str,
    body: dict[str, Any],
    headers: dict[str, str],
    timeout_seconds: float,
    transport: httpx.BaseTransport | None,
    provider_name: str,
) -> dict[str, Any]:
    with _posted(url, body, headers, timeout_seconds, transport, provider_name) as (response, _):
        response.read()
    return read_json_body(response, provider_name)


_FAILED_STATUSES = frozenset({"failed", "cancelled", "canceled", "expired"})
_TRUNCATED_REASONS = frozenset({"length", "max_tokens", "max_output_tokens", "MAX_TOKENS"})


def read_json_body(response: httpx.Response, provider_name: str) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError as exc:
        logger.warning("%s returned a non-JSON body: %s", provider_name, response.text[:LOG_EXCERPT_CHARS])
        raise ProviderError(
            f"{provider_name} returned a response that is not JSON", code="provider_malformed_response", retryable=True
        ) from exc
    if not isinstance(data, dict):
        raise ProviderError(f"{provider_name} returned an unexpected response shape", code="provider_malformed_response", retryable=True)
    if data.get("error") or data.get("type") == "error":
        logger.warning("%s returned an error inside a successful response: %s", provider_name, json.dumps(data)[:LOG_EXCERPT_CHARS])
        raise _account_error(provider_name, _reported_codes(data)) or ProviderError(
            f"{provider_name} reported an error", code="provider_error_body", retryable=True
        )
    status = str(data.get("status") or "").lower()
    if status in _FAILED_STATUSES:
        raise ProviderError(f"{provider_name} reported the request as {status}", code="provider_failed_response", retryable=True)
    if status == "incomplete":
        reason = (data.get("incomplete_details") or {}).get("reason") or "unknown reason"
        usage = data.get("usage") or {}
        raise_if_truncated(
            str(reason), provider_name, always=True, usage=(int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0))
        )
    return data


def raise_if_truncated(
    reason: str | None, provider_name: str, *, always: bool = False, usage: tuple[int, int] | None = None
) -> None:
    if always or (reason or "") in _TRUNCATED_REASONS:
        error = ProviderError(
            f"{provider_name} stopped before finishing the reply ({reason})", code="provider_incomplete", retryable=False
        )
        error.billed_tokens = usage if usage and any(usage) else None
        raise error


def parse_strict_json(text: str, schema: dict[str, Any] | None) -> dict[str, Any]:
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProviderError(f"Structured output was not valid JSON: {exc}", code="schema_mismatch", retryable=True) from exc
    if not isinstance(obj, dict):
        raise ProviderError("Structured output must be a JSON object", code="schema_mismatch", retryable=True)
    if schema:
        required = schema.get("required", [])
        missing = [k for k in required if k not in obj]
        if missing:
            raise ProviderError(
                f"Structured output missing required fields: {missing}",
                code="schema_mismatch",
                retryable=True,
            )
    return obj


STREAM_DONE: dict[str, Any] = {"type": "[DONE]"}


def iter_sse_data(response: httpx.Response) -> Generator[dict[str, Any], None, None]:
    for line in response.iter_lines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            yield STREAM_DONE
            continue
        if not data:
            continue
        try:
            event = json.loads(data)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            yield event


StreamState = dict[str, Any]
STREAM_UNSUPPORTED = "stream_unsupported"


def stream_sse_text(
    url: str,
    body: dict[str, Any],
    headers: dict[str, str],
    timeout_seconds: float,
    transport: httpx.BaseTransport | None,
    provider_name: str,
    read_event: Callable[[dict[str, Any], StreamState], str | None],
) -> Generator[str, None, StreamState]:
    state: StreamState = {"input_tokens": 0, "output_tokens": 0, "finish_reason": ""}
    parts: list[str] = []
    accepts = {**headers, "Accept": "text/event-stream"}
    with _posted(url, body, accepts, timeout_seconds, transport, provider_name) as (response, stream):
        if "text/event-stream" not in response.headers.get("content-type", ""):
            raise ProviderError(f"{provider_name} answered without streaming", code=STREAM_UNSUPPORTED, retryable=False)
        for event in iter_sse_data(response):
            if event is STREAM_DONE:
                state["finish_reason"] = state["finish_reason"] or "stop"
                continue
            piece = read_event(event, state)
            if piece:
                parts.append(piece)
                yield piece
            if event.get("type") != "ping":
                stream.made_progress()
    # A stream can end three ways: finished, cut off at the token limit, or failed part-way.
    # Only the first is an answer; the text streamed so far must not be passed on as complete.
    usage = (int(state["input_tokens"]), int(state["output_tokens"]))
    if state.get("error") or not state["finish_reason"]:
        logger.warning("%s stream failed part-way: %s", provider_name, str(state.get("error") or "no end of reply")[:LOG_EXCERPT_CHARS])
        error = _account_error(provider_name, _reported_codes(state)) or ProviderError(
            f"{provider_name} failed while streaming the reply", code="provider_stream_error", retryable=True
        )
        error.billed_tokens = usage if any(usage) else None
        raise error
    raise_if_truncated(str(state["finish_reason"]), provider_name, usage=usage)
    state["text"] = "".join(parts)
    return state


def read_chat_completions_event(event: dict[str, Any], state: StreamState) -> str | None:
    if event.get("error"):
        state["error"] = event["error"]
        return None
    usage = event.get("usage") or {}
    if usage:
        state["usage"] = usage
        state["input_tokens"] = int(usage.get("prompt_tokens", 0))
        state["output_tokens"] = int(usage.get("completion_tokens", 0))
    pieces = []
    message = state.setdefault("message", {"content": "", "reasoning_content": "", "tool_calls": {}})
    for choice in event.get("choices") or []:
        state["finish_reason"] = choice.get("finish_reason") or state["finish_reason"]
        delta = choice.get("delta") or {}
        pieces.append(delta.get("content") or "")
        message["reasoning_content"] += delta.get("reasoning_content") or ""
        for part in delta.get("tool_calls") or []:
            call = message["tool_calls"].setdefault(part.get("index", 0), {"id": "", "function": {"name": "", "arguments": ""}})
            function = part.get("function") or {}
            call["id"] = part.get("id") or call["id"]
            call["function"]["name"] += function.get("name") or ""
            call["function"]["arguments"] += function.get("arguments") or ""
    text = "".join(pieces)
    message["content"] += text
    return text


def chat_completions_body(state: StreamState) -> dict[str, Any]:
    message = state.get("message") or {}
    calls = message.get("tool_calls") or {}
    return {
        "choices": [
            {"finish_reason": state["finish_reason"], "message": {**message, "tool_calls": [calls[index] for index in sorted(calls)]}}
        ],
        "usage": state.get("usage") or {},
    }


def read_responses_event(event: dict[str, Any], state: StreamState) -> str | None:
    if event.get("type") == "response.output_text.delta":
        return str(event.get("delta") or "")
    kind = event.get("type")
    if kind == "response.output_item.done":
        state.setdefault("items", []).append(event.get("item") or {})
    elif kind in ("response.completed", "response.incomplete", "response.failed"):
        response = event.get("response") or {}
        state["response"] = response
        state["finish_reason"] = "completed"
        usage = response.get("usage") or {}
        state["input_tokens"] = int(usage.get("input_tokens", 0))
        state["output_tokens"] = int(usage.get("output_tokens", 0))
        if kind == "response.incomplete":
            reason = str((response.get("incomplete_details") or {}).get("reason") or "incomplete")
            if reason in _TRUNCATED_REASONS:
                state["finish_reason"] = reason
            else:
                state["error"] = f"incomplete: {reason}"
        elif kind == "response.failed":
            state["error"] = response.get("error") or "response failed"
    elif kind == "error":
        state["error"] = event.get("error") or event
    return None


def responses_body(state: StreamState) -> dict[str, Any]:
    response = state.get("response") or {}
    said = [{"type": "message", "content": [{"type": "output_text", "text": state.get("text", "")}]}]
    return {**response, "output": response.get("output") or state.get("items") or said}


def anthropic_input_tokens(usage: dict[str, Any]) -> int:
    """Every input token of an Anthropic call.

    Anthropic reports `input_tokens` as the uncached part only; tokens read from or written to the prompt
    cache are counted separately. This adapter always caches the system prompt, so leaving them out would
    hide most of the input from the run's token budget.
    """
    return (
        int(usage.get("input_tokens") or 0)
        + int(usage.get("cache_read_input_tokens") or 0)
        + int(usage.get("cache_creation_input_tokens") or 0)
    )


_ANTHROPIC_DELTAS = {"text_delta": "text", "input_json_delta": "partial_json", "thinking_delta": "thinking", "signature_delta": "signature"}


def read_anthropic_event(event: dict[str, Any], state: StreamState) -> str | None:
    kind = event.get("type")
    if kind == "message_start":
        usage = (event.get("message") or {}).get("usage") or {}
        state["usage"] = dict(usage)
        state["input_tokens"] = anthropic_input_tokens(usage)
    elif kind == "error":
        state["error"] = event.get("error") or "stream error"
    elif kind == "message_delta":
        state["output_tokens"] = int((event.get("usage") or {}).get("output_tokens", 0))
        state["finish_reason"] = (event.get("delta") or {}).get("stop_reason") or state["finish_reason"]
    elif kind == "content_block_start":
        state.setdefault("blocks", {})[event.get("index", 0)] = dict(event.get("content_block") or {})
    elif kind == "content_block_delta":
        delta = event.get("delta") or {}
        block = state.setdefault("blocks", {}).setdefault(event.get("index", 0), {"type": "text"})
        field = _ANTHROPIC_DELTAS.get(str(delta.get("type")))
        if field is not None:
            block[field] = str(block.get(field) or "") + str(delta.get(field) or "")
        if delta.get("type") == "text_delta":
            return str(delta.get("text") or "")
    return None


def anthropic_body(state: StreamState) -> dict[str, Any]:
    blocks = state.get("blocks") or {}
    content = []
    for index in sorted(blocks):
        block = dict(blocks[index])
        arguments = block.pop("partial_json", "")
        if block.get("type") == "tool_use":
            block["input"] = parse_arguments(arguments) if arguments else block.get("input") or {}
        if block.get("type") != "text" or block.get("text"):
            content.append(block)
    return {
        "content": content,
        "stop_reason": state["finish_reason"],
        "usage": {**(state.get("usage") or {}), "output_tokens": state["output_tokens"]},
    }

