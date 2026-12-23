import dataclasses
import http.server
import json
import socketserver
import tempfile
import threading
import time
import unittest
from decimal import Decimal
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.adapters.persistence.database import create_db_engine, create_session_factory, run_error
from app.adapters.persistence.orm_models import RunRow
from app.adapters.persistence.repositories.runs import PgRunRepository
from app.adapters.providers.anthropic_adapter import AnthropicMessagesAdapter
from app.adapters.providers.http_utils import classify_http_error, post_json, read_anthropic_event, stream_sse_text
from app.adapters.providers.openai_adapter import OpenAiResponsesAdapter
from app.api.main import create_app
from app.application.ports.providers import ModelRequest
from app.application.services.orchestration_service import InvestigationOrchestrator
from app.application.services.routing_service import CIRCUIT_OPEN_SECONDS
from app.bootstrap.container import build_container
from app.domain.errors import BudgetExhaustedError, DomainError, ProviderError, SpendingLimitError, TimeLimitError
from app.domain.limits import HUNG_CALL_SECONDS
from app.domain.models import RunMode, RunStatus
from app.domain.providers import AgentRole, ProviderId, RoutingPreset
from app.domain.run_errors import RunError, RunErrorCode
from tests.test_tool_loop import ToolCallingGateway, _publish_orders

WORKSPACE = "/api/v1/workspaces/ws1"
WORDS_FOR_PEOPLE = "Your credit balance is too low, see the billing page"


def _error(**fields) -> str:
    return json.dumps({"error": {"message": WORDS_FOR_PEOPLE, **fields}})


class TestProviderFailuresAreNamedByTheirCodes(unittest.TestCase):
    def test_what_each_provider_sends_for_the_same_trouble(self) -> None:
        cases = [
            ("wrong OpenAI key", 401, _error(type="invalid_request_error", code="invalid_api_key"), "key_refused"),
            ("wrong Anthropic key", 401, _error(type="authentication_error"), "key_refused"),
            ("wrong Gemini key", 400, _error(code=400, status="INVALID_ARGUMENT", details=[{"reason": "API_KEY_INVALID"}]), "key_refused"),
            ("key without permission", 403, _error(type="permission_error"), "key_refused"),
            ("OpenAI credit used up", 429, _error(type="insufficient_quota", code="credit_balance_exhausted"), "out_of_credit"),
            ("Anthropic billing", 402, _error(type="billing_error"), "out_of_credit"),
            ("Anthropic spend cap", 429, _error(type="rate_limit_error", details={"error_code": "enforced_spend_limit_reached"}), "out_of_credit"),
            ("no credit at another provider", 402, "Payment Required", "out_of_credit"),
            ("rate limit", 429, _error(type="rate_limit_error"), "provider_unavailable"),
            ("Anthropic overloaded", 529, _error(type="overloaded_error"), "provider_unavailable"),
            ("outage page", 503, "<html>Service Unavailable</html>", "provider_unavailable"),
            ("too long for the model", 400, _error(type="invalid_request_error", code="context_length_exceeded"), "run_limit"),
            ("too large a request", 413, _error(type="request_too_large"), "run_limit"),
            ("a model the key may not use", 403, _error(type="invalid_request_error", code="model_not_found"), "request_rejected"),
            ("unknown model", 404, _error(type="invalid_request_error", code="model_not_found"), "request_rejected"),
        ]
        for name, status, body, expected in cases:
            with self.subTest(name):
                failure = classify_http_error(status, body, "Provider")
                self.assertEqual(RunError.of(failure).code.value, expected)
                self.assertEqual(failure.retryable, expected == "provider_unavailable")
                self.assertNotIn(WORDS_FOR_PEOPLE, str(failure))
        self.assertIn("HTTP 404, model_not_found", str(failure))

    def test_a_refusal_inside_a_successful_reply_or_a_stream_keeps_its_cause(self) -> None:
        exhausted = {"error": {"type": "insufficient_quota", "message": WORDS_FOR_PEOPLE}}
        transport = httpx.MockTransport(lambda _: httpx.Response(200, json=exhausted))
        with self.assertRaises(ProviderError) as whole:
            post_json("https://provider.example", {}, {}, 5, transport, "Provider")
        events = f"data: {json.dumps({'type': 'error', **exhausted})}\n\n"
        transport = httpx.MockTransport(lambda _: httpx.Response(200, text=events, headers={"content-type": "text/event-stream"}))
        with self.assertRaises(ProviderError) as streamed:
            list(stream_sse_text("https://provider.example", {}, {}, 5, transport, "Provider", read_anthropic_event))
        for failure in (whole.exception, streamed.exception):
            self.assertEqual((failure.code, failure.retryable), ("provider_out_of_credit", False))

    def test_every_cause_has_a_code_and_anything_else_is_unexpected(self) -> None:
        cases: list[tuple[BaseException, str]] = [
            (TimeLimitError("x"), "time_limit"),
            (BudgetExhaustedError("x"), "run_limit"),
            (SpendingLimitError("x"), "spending_limit"),
            (ProviderError("x", code="model_refused"), "model_refused"),
            (ProviderError("x", code="provider_empty_response"), "unusable_reply"),
            (ProviderError("x", code="circuit_open"), "provider_unavailable"),
            (OperationalError("SELECT 1", {}, Exception("server closed the connection")), "database_unavailable"),
            (KeyError("x"), "unexpected"),
        ]
        for exc, expected in cases:
            with self.subTest(expected):
                self.assertEqual(run_error(exc).code.value, expected)
        self.assertEqual(RunErrorCode("a code from a later version"), RunErrorCode.UNEXPECTED)
        self.assertEqual(RunError.read({"error": "Saved before codes existed"}), RunError(RunErrorCode.UNEXPECTED, "Saved before codes existed"))
        self.assertIsNone(RunError.read({"status": "completed"}))


class _SlowProvider(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args: object) -> None:
        del args

    def do_POST(self) -> None:
        streams = self.path != "/whole"
        self.send_response(200)
        self.send_header("content-type", "text/event-stream" if streams else "application/json")
        self.end_headers()
        text = json.dumps({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "a"}})
        piece = {"/whole": " ", "/pings": 'data: {"type": "ping"}\n\n', "/comments": ": still here\n\n", "/writing": f"data: {text}\n\n"}[self.path]
        try:
            for _ in range(20):
                self.wfile.write(piece.encode())
                self.wfile.flush()
                time.sleep(0.05)
            self.wfile.write(b'data: {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}\n\n')
        except OSError:
            pass


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


class TestAProviderThatKeepsTheLineOpen(unittest.TestCase):
    def setUp(self) -> None:
        self.server = _Server(("127.0.0.1", 0), _SlowProvider)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def _call(self, path: str) -> str:
        url = f"http://127.0.0.1:{self.server.server_port}{path}"
        if path == "/whole":
            return str(post_json(url, {}, {}, 0.3, httpx.HTTPTransport(), "Provider"))
        return "".join(stream_sse_text(url, {}, {}, 0.3, httpx.HTTPTransport(), "Provider", read_anthropic_event))

    def test_a_reply_that_gets_nowhere_is_ended(self) -> None:
        for path in ("/whole", "/pings", "/comments"):
            with self.subTest(path):
                started = time.monotonic()
                with self.assertRaises(ProviderError) as ctx:
                    self._call(path)
                self.assertLess(time.monotonic() - started, 0.9)
                self.assertEqual((ctx.exception.code, ctx.exception.retryable), ("provider_timeout", True))
                self.assertIn("did not answer within 0.3 seconds", str(ctx.exception))

    def test_a_long_reply_that_keeps_coming_is_read_to_the_end(self) -> None:
        self.assertEqual(self._call("/writing"), "a" * 20)


class TestWhyNoModelCanBeUsed(unittest.TestCase):
    def setUp(self) -> None:
        artifacts = tempfile.TemporaryDirectory()
        self.addCleanup(artifacts.cleanup)
        self.container = build_container(artifact_root=artifacts.name)
        self.routing = self.container.routing_service
        self.routing._api_keys[ProviderId.OPENAI] = "test-key"
        self.policy = self.container.default_routing_policy

    def _refusal(self, *, tokens: int = 100, **policy) -> DomainError:
        request = ModelRequest("r", "run", AgentRole.DATA_SPECIALIST, "", ({"role": "user", "content": "hi"},))
        with self.assertRaises(DomainError) as ctx:
            self.routing.execute_step(request=request, policy=dataclasses.replace(self.policy, **policy), estimated_input_tokens=tokens)
        return ctx.exception

    def test_the_reason_names_what_would_help(self) -> None:
        openai = [m for m in self.container.model_profiles.values() if m.provider_id == ProviderId.OPENAI]
        self.assertEqual(RunError.of(self._refusal(tokens=50_000_000)).code, RunErrorCode.RUN_LIMIT)
        with patch.dict(self.routing._models, {m.model_id: dataclasses.replace(m, input_price_per_1m=None) for m in openai}):
            self.assertEqual(RunError.of(self._refusal(hard_cost_ceiling_usd=Decimal("1"))).code, RunErrorCode.SPENDING_LIMIT)
        self.routing.set_paused_providers(lambda: frozenset({ProviderId.OPENAI, ProviderId.GROQ}))
        paused = self._refusal()
        self.assertEqual(RunError.of(paused).code, RunErrorCode.PROVIDER_PAUSED)
        self.assertTrue(str(paused).endswith("paused providers: OpenAI"), str(paused))
        self.routing.set_paused_providers(frozenset)
        self.routing._api_keys.clear()
        self.assertEqual(RunError.of(self._refusal()).code, RunErrorCode.NO_PROVIDER)
        self.assertIn("API key", str(self._refusal()))

    def test_a_provider_that_keeps_failing_is_not_reported_as_a_missing_key(self) -> None:
        for model in self.container.model_profiles.values():
            for _ in range(5):
                self.routing._circuits.record_transient_failure(f"{model.provider_id.value}:{model.model_id}")
        resting = self._refusal()
        self.assertEqual(RunError.of(resting).code, RunErrorCode.PROVIDER_UNAVAILABLE)
        self.assertIn(f"{CIRCUIT_OPEN_SECONDS:g} seconds", str(resting))

    def test_a_hung_call_gets_one_more_try(self) -> None:
        calls: list[str] = []

        def hang(request: httpx.Request) -> httpx.Response:
            calls.append(str(request.url))
            raise httpx.ReadTimeout("no reply", request=request)

        self.container.providers.register(OpenAiResponsesAdapter(transport=httpx.MockTransport(hang)))
        with patch.object(self.routing, "_sleep"):
            failure = self._refusal(fallback_enabled=False, preset=RoutingPreset.BALANCED)
        self.assertEqual((RunError.of(failure).code, len(calls)), (RunErrorCode.PROVIDER_TIMEOUT, 2))

    def test_a_refused_key_is_not_tried_on_the_providers_other_models(self) -> None:
        asked: list[str] = []

        def only_anthropic_answers(request: httpx.Request) -> httpx.Response:
            asked.append(json.loads(request.content)["model"])
            if "openai" in request.url.host:
                return httpx.Response(401, text=_error(code="invalid_api_key"))
            return httpx.Response(200, json={"content": [{"type": "text", "text": "North leads."}], "stop_reason": "end_turn"})

        transport = httpx.MockTransport(only_anthropic_answers)
        self.container.providers.register(OpenAiResponsesAdapter(transport=transport))
        self.container.providers.register(AnthropicMessagesAdapter(transport=transport))
        role = AgentRole.DATA_SPECIALIST
        suited = [m.model_id for m in self.container.model_profiles.values() if role in m.roles and m.provider_id == ProviderId.OPENAI]
        self.assertGreaterEqual(len(suited), 3)
        route = (*suited, "claude-sonnet-5-5")
        policy = dataclasses.replace(self.policy, role_routes={role: route})
        request = ModelRequest("r", "run", role, "", ({"role": "user", "content": "hi"},))
        with self.assertRaises(ProviderError) as ctx:
            self.routing.execute_step(request=request, policy=policy, estimated_input_tokens=100)
        self.assertEqual((RunError.of(ctx.exception).code, asked), (RunErrorCode.KEY_REFUSED, [suited[0]]))
        self.routing._api_keys[ProviderId.ANTHROPIC] = "test-key"
        asked.clear()
        response = self.routing.execute_step(request=request, policy=policy, estimated_input_tokens=100)
        self.assertEqual((response.text, asked), ("North leads.", [suited[0], "claude-sonnet-5-5"]))

    def test_a_model_that_hangs_leaves_time_for_the_next_one(self) -> None:
        waits: list[float] = []

        def only_the_second_answers(request: httpx.Request) -> httpx.Response:
            waits.append(request.extensions["timeout"]["read"])
            if len(waits) == 1:
                raise httpx.ReadTimeout("no reply", request=request)
            message = {"type": "message", "content": [{"type": "output_text", "text": "North leads."}]}
            return httpx.Response(200, json={"status": "completed", "output": [message]})

        self.container.providers.register(OpenAiResponsesAdapter(transport=httpx.MockTransport(only_the_second_answers)))
        request = ModelRequest("r", "run", AgentRole.DATA_SPECIALIST, "", ({"role": "user", "content": "hi"},), timeout_seconds=120)
        response = self.routing.execute_step(
            request=request, policy=self.policy, estimated_input_tokens=100, deadline=time.monotonic() + 120
        )
        self.assertEqual(response.text, "North leads.")
        self.assertEqual(len(waits), 2)
        self.assertLessEqual(waits[0], 60)
        self.assertGreaterEqual(waits[1], HUNG_CALL_SECONDS)


class _StopsAfterQuerying(ToolCallingGateway):
    def __init__(self, *roles: AgentRole) -> None:
        super().__init__()
        self.failing = roles

    def invoke(self, request, provider_profile, model_profile, api_key):
        if request.role in self.failing and (request.role != AgentRole.DATA_SPECIALIST or any(m.get("role") == "tool" for m in request.messages)):
            raise ProviderError("OpenAI is temporarily unavailable (HTTP 503)", code="provider_transient_error", retryable=False)
        return super().invoke(request, provider_profile, model_profile, api_key)


class TestAFailedQuestionSaysWhy(unittest.TestCase):
    def setUp(self) -> None:
        artifacts = tempfile.TemporaryDirectory()
        self.addCleanup(artifacts.cleanup)
        self.container = build_container(artifact_root=artifacts.name)
        self.container.routing_service._api_keys[ProviderId.OPENAI] = "test-key"

    def _finish(self, mode: RunMode) -> tuple[dict, list]:
        events: list = []
        InvestigationOrchestrator(self.container).execute_local(
            run_id=f"run_{mode.value}", workspace_id="ws1", question="Total by region?", mode=mode, snapshot_id="snap1",
            snapshot=_publish_orders(self.container), emit_event=events.append,
        )
        return next(e.payload for e in events if e.type.value == "run.finished"), events

    def test_the_code_reaches_the_run_its_list_and_its_events(self) -> None:
        refuse = httpx.MockTransport(lambda _: httpx.Response(401, text=_error(code="invalid_api_key")))
        self.container.providers.register(OpenAiResponsesAdapter(transport=refuse))
        app = create_app(self.container)
        client = TestClient(app)
        for mode in ("quick", "deep"):
            with self.subTest(mode):
                run_id = client.post(f"{WORKSPACE}/runs", json={"question": "Total?", "mode": mode, "execute_inline": True}).json()["run_id"]
                told = {"error": "OpenAI refused the API key (HTTP 401)", "error_code": "key_refused"}
                run = client.get(f"{WORKSPACE}/runs/{run_id}").json()
                self.assertEqual((run["status"], run["answer"]["summary_markdown"]), ("failed", ""))
                listed = next(r for r in client.get(f"{WORKSPACE}/runs").json()["runs"] if r["run_id"] == run_id)
                events = app.state.repo_events.list_after(run_id, 0)
                finished = next(e.payload for e in events if e.type.value == "run.finished")
                step = next(e.payload for e in events if e.type.value == "task.status" and e.payload["status"] == "failed")
                for source in (run, listed, finished, step):
                    self.assertEqual({key: source[key] for key in told}, told)

    def test_an_answer_nobody_wrote_is_a_failure(self) -> None:
        self.container.providers.register(_StopsAfterQuerying(*(role for role in AgentRole if role != AgentRole.PLANNER)))
        for mode in RunMode:
            with self.subTest(mode.value):
                finished, events = self._finish(mode)
                self.assertEqual((finished["status"], finished["error_code"]), ("failed", "provider_unavailable"))
                self.assertTrue(any(e.type.value == "tool.result" and e.payload.get("evidence_id") for e in events))
                shown = "".join(
                    "\x00" if e.type.value == "answer.reset" else str(e.payload["text"]) for e in events if e.type.value.startswith("answer.")
                )
                self.assertEqual(shown.rpartition("\x00")[2], "")

    def test_a_step_that_stopped_does_not_sink_an_investigation_others_could_finish(self) -> None:
        self.container.providers.register(_StopsAfterQuerying(AgentRole.DATA_SPECIALIST))
        finished, _ = self._finish(RunMode.DEEP)
        self.assertEqual(finished["status"], "completed")
        self.assertNotIn("error_code", finished)

    def test_a_failure_saved_before_codes_existed_is_still_readable(self) -> None:
        runs = PgRunRepository(create_session_factory(create_db_engine()))
        runs.create_run(run_id="run_old", workspace_id="ws1", conversation_id="c", mode="quick", status="queued", question="q")
        runs.update_status("run_old", RunStatus.FAILED, outcome="failed", error=RunError(RunErrorCode.UNEXPECTED, "t1_analyze: failed"))
        with runs._sf() as db, db.begin():
            row = db.get(RunRow, "run_old")
            row.answer_json = {k: v for k, v in row.answer_json.items() if k != "error_code"}
        run = runs.get_run("run_old")
        self.assertEqual((run["error"], run["error_code"]), ("t1_analyze: failed", "unexpected"))


if __name__ == "__main__":
    unittest.main()
