from dataclasses import replace
from decimal import Decimal
from enum import IntEnum
import json
import random
import threading
import time
from typing import Any, Callable, Generator, cast
import uuid

from opentelemetry import trace

from app.adapters.providers.registry import ProviderRegistry
from app.application.ports.clock import Clock
from app.adapters.providers.http_utils import STREAM_UNSUPPORTED
from app.application.ports.providers import BudgetLedger, ModelRequest, ModelResponse
from app.application.prompts import current_prompt
from app.application.services.text_utils import clean_single_line
from app.domain.errors import CircuitOpenError, DomainError, ProviderBusyError, ProviderError, SpendingLimitError
from app.domain.limits import (
    CHARS_PER_TOKEN,
    DEFAULT_GLOBAL_LIMITS,
    HUNG_CALL_SECONDS,
    RETRY_BACKOFF_BASE_SECONDS,
    RETRY_BACKOFF_MAX_SECONDS,
)
from app.domain.providers import (
    AgentRole,
    CircuitBreakerState,
    CircuitStatus,
    ModelProfile,
    ProviderId,
    ProviderProfile,
    RoutingPolicy,
    RoutingPreset,
)

_tracer = trace.get_tracer("stitch.routing")


def _drain(stream: Generator[str, None, ModelResponse], on_piece: Callable[[str], None]) -> ModelResponse:
    while True:
        try:
            piece = next(stream)
        except StopIteration as done:
            return cast(ModelResponse, done.value)
        on_piece(piece)


def routing_policy_from_saved(saved: dict[str, Any] | None, default: RoutingPolicy, workspace_id: str = "") -> RoutingPolicy:
    if not saved:
        return default if default.workspace_id == workspace_id else replace(default, workspace_id=workspace_id)
    raw_routes = saved.get("role_routes") or {}
    routes = dict(default.role_routes)
    if isinstance(raw_routes, dict):
        routes.update(
            {
                AgentRole(role): tuple(models)
                for role, models in raw_routes.items()
                if role in AgentRole._value2member_map_
            }
        )
    raw_providers = saved.get("allowed_providers")
    providers = (
        tuple(ProviderId(p) for p in raw_providers if p in ProviderId._value2member_map_)
        if isinstance(raw_providers, list)
        else default.allowed_providers
    )
    ceiling = saved.get("hard_cost_ceiling_usd")
    return RoutingPolicy(
        policy_version=int(saved.get("policy_version", default.policy_version)),
        preset=RoutingPreset(saved.get("preset", default.preset.value)),
        fallback_enabled=bool(saved.get("fallback_enabled", default.fallback_enabled)),
        role_routes=routes,
        allowed_providers=providers,
        hard_cost_ceiling_usd=Decimal(str(ceiling)) if ceiling is not None else None,
        workspace_id=workspace_id,
    )


LATENCY_EWMA_WEIGHT = 0.3
CIRCUIT_WINDOW_SECONDS = 60.0
CIRCUIT_OPEN_SECONDS = 30.0
# How long to wait for a free request slot on a provider that is at its concurrency limit: briefly when another model
# can take over, longer when this is the only model left (bounded by the call's own timeout).
BUSY_WAIT_SECONDS = 2.0
BUSY_WAIT_MAX_SECONDS = 30.0


def context_token_sections(request: ModelRequest) -> dict[str, int]:
    sizes: dict[str, int] = {"system": 0, "user": 0, "assistant": 0, "tool": 0}
    for message in request.messages:
        role = str(message.get("role") or "user")
        key = role if role in sizes else "user"
        sizes[key] += len(json.dumps(message.get("content"), default=str))
        if message.get("tool_calls"):
            sizes["assistant"] += len(json.dumps(message["tool_calls"], default=str))
    tools = sum(len(t.name) + len(t.description) + len(json.dumps(t.parameters_schema, default=str)) for t in request.tools)
    sections = {f"context.tokens.{key}": value // CHARS_PER_TOKEN for key, value in sizes.items()}
    sections["context.tokens.tool_definitions"] = tools // CHARS_PER_TOKEN
    return sections


class _Obstacle(IntEnum):
    UNSUITABLE = 1
    NO_KEY = 2
    PAUSED = 3
    TOO_LONG = 4
    UNPRICED = 5
    RESTING = 6


class CredentialSemaphorePool:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._semaphores: dict[str, threading.BoundedSemaphore] = {}

    def acquire(self, key: str, max_concurrent: int, timeout: float = 2.0) -> bool:
        with self._lock:
            sem = self._semaphores.get(key)
            if sem is None:
                sem = threading.BoundedSemaphore(max(1, max_concurrent))
                self._semaphores[key] = sem
        return sem.acquire(timeout=timeout)

    def release(self, key: str) -> None:
        with self._lock:
            sem = self._semaphores.get(key)
        if sem is not None:
            try:
                sem.release()
            except ValueError:
                pass


class CircuitBreakerManager:
    def __init__(
        self,
        clock: Clock,
        failure_threshold: int = 5,
        window_seconds: float = CIRCUIT_WINDOW_SECONDS,
        open_seconds: float = CIRCUIT_OPEN_SECONDS,
    ) -> None:
        self._clock = clock
        self._threshold = failure_threshold
        self._window = window_seconds
        self._open_seconds = open_seconds
        self._states: dict[str, CircuitBreakerState] = {}
        self._lock = threading.RLock()

    def get_state(self, key: str) -> CircuitBreakerState:
        with self._lock:
            now = self._clock.monotonic()
            st = self._states.get(key, CircuitBreakerState(key=key))
            if st.status == CircuitStatus.OPEN and st.opened_at is not None:
                if now - st.opened_at >= self._open_seconds:
                    st = CircuitBreakerState(
                        key=key,
                        status=CircuitStatus.HALF_OPEN,
                        failure_timestamps=st.failure_timestamps,
                        opened_at=st.opened_at,
                        half_open_probe_in_flight=False,
                    )
                    self._states[key] = st
            return st

    def try_acquire(self, key: str) -> bool:
        with self._lock:
            st = self.get_state(key)
            if st.status == CircuitStatus.CLOSED:
                return True
            if st.status == CircuitStatus.HALF_OPEN and not st.half_open_probe_in_flight:
                self._states[key] = CircuitBreakerState(
                    key=key,
                    status=CircuitStatus.HALF_OPEN,
                    failure_timestamps=st.failure_timestamps,
                    opened_at=st.opened_at,
                    half_open_probe_in_flight=True,
                )
                return True
            return False

    def release_probe(self, key: str) -> None:
        with self._lock:
            st = self._states.get(key)
            if st is not None and st.status == CircuitStatus.HALF_OPEN and st.half_open_probe_in_flight:
                self._states[key] = CircuitBreakerState(
                    key=key,
                    status=CircuitStatus.HALF_OPEN,
                    failure_timestamps=st.failure_timestamps,
                    opened_at=st.opened_at,
                    half_open_probe_in_flight=False,
                )

    def record_success(self, key: str) -> None:
        with self._lock:
            self._states[key] = CircuitBreakerState(key=key, status=CircuitStatus.CLOSED)

    def record_transient_failure(self, key: str) -> CircuitBreakerState:
        with self._lock:
            now = self._clock.monotonic()
            st = self.get_state(key)
            recent = tuple(ts for ts in st.failure_timestamps if now - ts <= self._window) + (now,)
            if st.status == CircuitStatus.HALF_OPEN or len(recent) >= self._threshold:
                new_st = CircuitBreakerState(
                    key=key,
                    status=CircuitStatus.OPEN,
                    failure_timestamps=recent,
                    opened_at=now,
                    half_open_probe_in_flight=False,
                )
            else:
                new_st = CircuitBreakerState(
                    key=key,
                    status=CircuitStatus.CLOSED,
                    failure_timestamps=recent,
                )
            self._states[key] = new_st
            return new_st



def _backoff_seconds(retry: int, retry_after: float | None, timeout_seconds: int) -> float:
    """How long to wait before trying the same model again: what the provider asked for, else exponential with jitter."""
    ceiling = min(RETRY_BACKOFF_MAX_SECONDS, max(1.0, timeout_seconds / 2))
    if retry_after is not None:
        return min(max(retry_after, 0.0), ceiling)
    return min(RETRY_BACKOFF_BASE_SECONDS * float(2 ** (retry - 1)) + random.uniform(0, 0.25), ceiling)


class RoutingService:
    def _sleep(self, seconds: float) -> None:
        """Wait before retrying a rate-limited model. A method so tests can replace it."""
        time.sleep(seconds)

    def __init__(
        self,
        providers: ProviderRegistry,
        provider_profiles: dict[ProviderId, ProviderProfile],
        model_profiles: dict[str, ModelProfile],
        circuit_breakers: CircuitBreakerManager,
        budget_ledger: BudgetLedger,
        api_keys: dict[ProviderId, str],
        semaphores: CredentialSemaphorePool | None = None,
    ) -> None:
        self._providers = providers
        self._provider_profiles = provider_profiles
        self._models = model_profiles
        self._circuits = circuit_breakers
        self._ledger = budget_ledger
        self._api_keys = api_keys
        self._semaphores = semaphores or CredentialSemaphorePool()
        self._latency_ms: dict[str, float] = {}
        self._workspace_keys: dict[tuple[str, ProviderId], str] = {}
        self._keys_lock = threading.Lock()
        self._paused_providers: Callable[[], frozenset[ProviderId]] = frozenset

    def record_latency(self, model_id: str, latency_ms: int) -> None:
        previous = self._latency_ms.get(model_id)
        self._latency_ms[model_id] = latency_ms if previous is None else previous * (1 - LATENCY_EWMA_WEIGHT) + latency_ms * LATENCY_EWMA_WEIGHT

    def set_workspace_key(self, workspace_id: str, provider: ProviderId, api_key: str) -> None:
        with self._keys_lock:
            self._workspace_keys[(workspace_id, provider)] = api_key

    def clear_workspace_key(self, workspace_id: str, provider: ProviderId) -> None:
        with self._keys_lock:
            self._workspace_keys.pop((workspace_id, provider), None)

    def replace_workspace_keys(self, workspace_id: str, keys: dict[ProviderId, str]) -> None:
        """Make `keys` the workspace's full set of saved keys in one step: providers missing from it lose theirs."""
        with self._keys_lock:
            kept = {slot: key for slot, key in self._workspace_keys.items() if slot[0] != workspace_id}
            kept.update({(workspace_id, provider): key for provider, key in keys.items() if key})
            self._workspace_keys = kept

    def api_key_for(self, provider: ProviderId, workspace_id: str) -> str:
        return self._workspace_keys.get((workspace_id, provider)) or self._api_keys.get(provider, "")

    def set_paused_providers(self, source: Callable[[], frozenset[ProviderId]]) -> None:
        self._paused_providers = source

    def set_budget_ledger(self, budget_ledger: BudgetLedger) -> None:
        self._ledger = budget_ledger

    def attempts_used(self, run_id: str) -> int:
        return int(str(self._ledger.get_run_totals(run_id).get("used_attempts", 0)))

    def tokens_left(self, run_id: str) -> int:
        return self._ledger.token_limit(run_id) - int(str(self._ledger.get_run_totals(run_id).get("total_tokens", 0)))

    def select_candidates(
        self,
        *,
        role: AgentRole,
        policy: RoutingPolicy,
        requires_structured: bool,
        requires_tools: bool,
        requires_streaming: bool,
        estimated_input_tokens: int,
        manual_model_id: str | None = None,
    ) -> list[ModelProfile]:
        obstacles = self._obstacles(
            role=role,
            policy=policy,
            requires_structured=requires_structured,
            requires_tools=requires_tools,
            requires_streaming=requires_streaming,
            estimated_input_tokens=estimated_input_tokens,
            manual_model_id=manual_model_id,
        )
        return self._usable(obstacles, policy, manual_model_id)

    def _usable(
        self, obstacles: dict[str, _Obstacle | None], policy: RoutingPolicy, manual_model_id: str | None
    ) -> list[ModelProfile]:
        eligible = [self._models[model_id] for model_id, obstacle in obstacles.items() if obstacle is None]
        if policy.preset == RoutingPreset.COST and not manual_model_id:
            eligible.sort(
                key=lambda m: (m.input_price_per_1m or Decimal("999999"))
                + (m.output_price_per_1m or Decimal("999999"))
            )
        elif policy.preset == RoutingPreset.LATENCY and not manual_model_id:
            eligible.sort(key=lambda m: self._latency_ms.get(m.model_id, float("inf")))
        elif policy.preset == RoutingPreset.QUALITY and not manual_model_id:
            eligible.sort(key=lambda m: (not m.capabilities.reasoning_tokens, -m.context_window))
        return eligible

    def _obstacles(
        self,
        *,
        role: AgentRole,
        policy: RoutingPolicy,
        requires_structured: bool,
        requires_tools: bool,
        requires_streaming: bool,
        estimated_input_tokens: int,
        manual_model_id: str | None,
    ) -> dict[str, _Obstacle | None]:
        paused = self._paused_providers()

        def obstacle(model: ModelProfile | None) -> _Obstacle | None:
            if model is None or not model.enabled or model.provider_id not in policy.allowed_providers or role not in model.roles:
                return _Obstacle.UNSUITABLE
            caps = model.capabilities
            if (
                (requires_structured and not caps.structured_output)
                or (requires_tools and not caps.tool_calling)
                or (requires_structured and requires_tools and not caps.structured_with_tools)
                or (requires_streaming and not caps.streaming)
            ):
                return _Obstacle.UNSUITABLE
            if not self.api_key_for(model.provider_id, policy.workspace_id):
                return _Obstacle.NO_KEY
            if model.provider_id in paused:
                return _Obstacle.PAUSED
            if estimated_input_tokens + model.max_output_tokens > model.context_window:
                return _Obstacle.TOO_LONG
            if policy.hard_cost_ceiling_usd is not None and (model.input_price_per_1m is None or model.output_price_per_1m is None):
                return _Obstacle.UNPRICED
            if self._circuits.get_state(f"{model.provider_id.value}:{model.model_id}").status == CircuitStatus.OPEN:
                return _Obstacle.RESTING
            return None

        model_ids = [manual_model_id] if manual_model_id else policy.role_routes.get(role, ())
        return {model_id: obstacle(self._models.get(model_id)) for model_id in model_ids}

    def _no_candidate(self, role: AgentRole, obstacles: dict[str, _Obstacle | None]) -> DomainError:
        nearest = max((found for found in obstacles.values() if found is not None), default=_Obstacle.UNSUITABLE)
        met_by = [self._models[model_id] for model_id, found in obstacles.items() if found == nearest and model_id in self._models]
        providers = ", ".join(sorted({model.provider_id.label for model in met_by}))
        if nearest == _Obstacle.RESTING:
            return CircuitOpenError(
                f"The AI provider ({providers}) failed several times in a row, so it gets {CIRCUIT_OPEN_SECONDS:g} seconds before the next try."
            )
        if nearest == _Obstacle.UNPRICED:
            return SpendingLimitError("The spending limit only allows models with a known price, and none of the chosen models has one.")
        if nearest == _Obstacle.TOO_LONG:
            return ProviderError("The question and the data read for it are too long for every chosen model.", code="context_too_long")
        if nearest == _Obstacle.PAUSED:
            return ProviderError(
                f"No chosen model can be used right now; paused providers: {providers}",
                code="provider_paused",
                remediation="Resume the provider in Settings, or choose a model from another one.",
            )
        return ProviderError(
            f"None of the chosen models {'has an API key' if nearest == _Obstacle.NO_KEY else f'can do this step ({role.value})'}.",
            code="no_eligible_route",
            remediation="Add an API key or choose another model in Settings.",
        )

    def execute_step(
        self,
        *,
        request: ModelRequest,
        policy: RoutingPolicy,
        estimated_input_tokens: int,
        manual_model_id: str | None = None,
        on_delta: Callable[[str], None] | None = None,
        on_reset: Callable[[], None] | None = None,
        deadline: float | None = None,
    ) -> ModelResponse:
        partial = [False]

        def seconds_left() -> float | None:
            return None if deadline is None else deadline - time.monotonic()

        def emit(piece: str) -> None:
            partial[0] = True
            if on_delta is not None:
                on_delta(piece)

        obstacles = self._obstacles(
            role=request.role,
            policy=policy,
            requires_structured=request.structured_schema is not None,
            requires_tools=bool(request.tools),
            requires_streaming=request.stream,
            estimated_input_tokens=estimated_input_tokens,
            manual_model_id=manual_model_id,
        )
        candidates = self._usable(obstacles, policy, manual_model_id)
        if not candidates:
            raise self._no_candidate(request.role, obstacles)

        max_attempts = DEFAULT_GLOBAL_LIMITS.max_attempts_per_logical_step
        prompt = current_prompt()
        context_sections = context_token_sections(request)
        max_repairs = DEFAULT_GLOBAL_LIMITS.max_schema_repairs_per_step
        attempts_used = 0
        repairs_used = 0
        last_error: Exception | None = None
        skipped_busy = False
        recovering: dict[ProviderId, float] = {}
        turned_away: set[ProviderId] = set()

        for idx, model in enumerate(candidates):
            if attempts_used >= max_attempts:
                break
            if idx > 0 and not policy.fallback_enabled:
                break
            if model.provider_id in turned_away:
                continue
            # The first attempt runs even when the time is up; retries and fallbacks only use time the step has left.
            left = seconds_left() if attempts_used else None
            if left is not None and left <= 0:
                break
            # Another model of a failing provider is tried at once, but the last attempt gives the provider time to recover.
            pause = recovering.get(model.provider_id, 0.0) if attempts_used == max_attempts - 1 else 0.0
            if left is not None and pause >= left:
                break

            cb_key = f"{model.provider_id.value}:{model.model_id}"
            if not self._circuits.try_acquire(cb_key):
                continue
            if pause:
                self._sleep(pause)

            prov_profile = self._provider_profiles[model.provider_id]
            sem_key = f"cred:{model.provider_id.value}"
            # With another model to fall back to, failing over is faster than waiting. Without one, waiting is all we have.
            last_resort = not policy.fallback_enabled or all(other.provider_id in turned_away for other in candidates[idx + 1 :])
            slot_wait = min(float(request.timeout_seconds), BUSY_WAIT_MAX_SECONDS) if last_resort else BUSY_WAIT_SECONDS
            if left is not None:
                slot_wait = min(slot_wait, left)
            if not self._semaphores.acquire(sem_key, prov_profile.max_concurrent_requests, timeout=slot_wait):
                self._circuits.release_probe(cb_key)
                skipped_busy = True
                continue

            current_request = request
            transient_retries = 0
            while attempts_used < max_attempts:
                left = seconds_left()
                if left is not None:
                    if attempts_used and left <= 0:
                        break
                    share = max(HUNG_CALL_SECONDS, left / 2)
                    most = min(share, left) if attempts_used else share
                    current_request = replace(current_request, timeout_seconds=max(1, min(current_request.timeout_seconds, int(most))))
                attempts_used += 1
                attempt_id = f"att_{uuid.uuid4().hex[:12]}"
                op_id = f"op_{request.request_id}"
                max_tokens = estimated_input_tokens + min(request.max_output_tokens, model.max_output_tokens)
                cost_unknown = model.input_price_per_1m is None or model.output_price_per_1m is None
                est_cost: Decimal | None = None
                if not cost_unknown and model.input_price_per_1m is not None and model.output_price_per_1m is not None:
                    est_cost = (
                        Decimal(estimated_input_tokens) * model.input_price_per_1m
                        + Decimal(min(request.max_output_tokens, model.max_output_tokens)) * model.output_price_per_1m
                    ) / Decimal("1000000")

                try:
                    reservation = self._ledger.reserve(
                        run_id=request.run_id,
                        operation_id=op_id,
                        attempt_id=attempt_id,
                        estimated_tokens=max_tokens,
                        estimated_cost_usd=est_cost,
                        cost_is_unknown=cost_unknown,
                        hard_cost_ceiling_usd=policy.hard_cost_ceiling_usd,
                        provider_id=model.provider_id.value,
                        model_id=model.model_id,
                        role=request.role.value,
                        prompt_id=prompt.template_id if prompt else "",
                        prompt_version=prompt.version if prompt else "",
                    )
                except BaseException:
                    self._semaphores.release(sem_key)
                    self._circuits.release_probe(cb_key)
                    raise

                gateway = self._providers.get(model.provider_id)
                api_key = self.api_key_for(model.provider_id, policy.workspace_id)

                if partial[0] and on_reset is not None:
                    on_reset()
                partial[0] = False
                started = time.monotonic()
                stream_fn = getattr(gateway, "stream", None)
                streams = (
                    on_delta is not None
                    and model.capabilities.streaming
                    and stream_fn is not None
                    and current_request.structured_schema is None
                )
                try:
                    with _tracer.start_as_current_span(
                        "model.call",
                        attributes={
                            "llm.provider": model.provider_id.value,
                            "llm.model": model.model_id,
                            "llm.role": request.role.value,
                            "llm.streaming": bool(streams),
                            "run.id": request.run_id,
                            "llm.prompt_id": prompt.template_id if prompt else "",
                            "llm.prompt_version": prompt.version if prompt else "",
                            **context_sections,
                        },
                    ) as span:
                        if streams and stream_fn is not None:
                            try:
                                resp = _drain(stream_fn(current_request, prov_profile, model, api_key), emit)
                            except ProviderError as stream_exc:
                                if stream_exc.code != STREAM_UNSUPPORTED or partial[0]:
                                    raise
                                resp = gateway.invoke(current_request, prov_profile, model, api_key)
                                emit(resp.text)
                        else:
                            resp = gateway.invoke(current_request, prov_profile, model, api_key)
                        if not resp.text.strip() and not resp.tool_calls and resp.structured_output is None and not resp.refusal_reason:
                            raise ProviderError(
                                f"{model.provider_id.label} returned an empty reply", code="provider_empty_response", retryable=True
                            )
                        span.set_attribute("llm.input_tokens", resp.input_tokens)
                        span.set_attribute("llm.output_tokens", resp.output_tokens + resp.reasoning_tokens)
                        span.set_attribute("llm.cached_input_tokens", resp.cached_input_tokens)
                except ProviderError as exc:
                    last_error = exc
                    if exc.billed_tokens:
                        # The provider billed this reply before cutting it off, so it counts against the run.
                        billed_in, billed_out = exc.billed_tokens
                        self._ledger.settle(
                            reservation.reservation_id, billed_in + billed_out, model.call_cost_usd(billed_in, billed_out)
                        )
                    else:
                        self._ledger.release_unresolved(reservation.reservation_id, str(exc))
                    if exc.code == "schema_mismatch" and repairs_used < max_repairs and attempts_used < max_attempts:
                        repairs_used += 1
                        clean_err = clean_single_line(exc, limit=200)
                        current_request = ModelRequest(
                            request_id=f"{request.request_id}_repair",
                            run_id=request.run_id,
                            role=request.role,
                            model_id=model.model_id,
                            messages=request.messages
                            + ({"role": "user", "content": f"Fix JSON schema error: '{clean_err}'. Output valid JSON conforming to the schema only."},),
                            tools=request.tools,
                            structured_schema=request.structured_schema,
                            stream=request.stream,
                            max_output_tokens=request.max_output_tokens,
                            temperature=0.0,
                            timeout_seconds=request.timeout_seconds,
                            tool_choice=request.tool_choice,
                        )
                        continue
                    timed_out_twice = exc.code == "provider_timeout" and transient_retries > 0
                    if exc.retryable and last_resort and not timed_out_twice and attempts_used < max_attempts:
                        transient_retries += 1
                        wait = _backoff_seconds(transient_retries, exc.retry_after, request.timeout_seconds)
                        left = seconds_left()
                        if left is None or wait < left:
                            self._sleep(wait)
                            continue
                    if exc.retryable:
                        self._circuits.record_transient_failure(cb_key)
                        recovering[model.provider_id] = _backoff_seconds(attempts_used, exc.retry_after, request.timeout_seconds)
                    if exc.whole_account:
                        turned_away.add(model.provider_id)
                    break
                except Exception as exc:  # noqa: BLE001
                    last_error = exc
                    self._ledger.release_unresolved(reservation.reservation_id, str(exc))
                    self._circuits.record_transient_failure(cb_key)
                    break
                else:
                    try:
                        self._circuits.record_success(cb_key)
                        actual_tokens = resp.input_tokens + resp.output_tokens + resp.reasoning_tokens
                        actual_cost = resp.reported_cost_usd
                        if actual_cost is None and not cost_unknown:
                            actual_cost = model.call_cost_usd(
                                resp.input_tokens,
                                resp.output_tokens + resp.reasoning_tokens,
                                resp.cached_input_tokens,
                                resp.cache_write_input_tokens,
                            )
                        latency_ms = int((time.monotonic() - started) * 1000)
                        self.record_latency(model.model_id, latency_ms)
                        self._ledger.settle(
                            reservation.reservation_id,
                            actual_tokens,
                            actual_cost,
                            latency_ms=latency_ms,
                            cached_input_tokens=resp.cached_input_tokens or None,
                        )
                    finally:
                        self._semaphores.release(sem_key)
                    return resp
            self._semaphores.release(sem_key)
            self._circuits.release_probe(cb_key)

        if partial[0] and on_reset is not None:
            on_reset()
        if last_error:
            raise last_error
        if skipped_busy:
            raise ProviderBusyError(
                "Every eligible model is busy: its provider is already handling as many requests as it allows.",
                remediation="Try again in a moment, or raise max_concurrent_requests for that provider in config/providers.yaml.",
            )
        raise self._no_candidate(request.role, {model.model_id: _Obstacle.RESTING for model in candidates})
