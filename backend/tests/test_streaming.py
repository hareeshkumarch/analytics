import json
import tempfile
import unittest
from decimal import Decimal

import httpx

from app.adapters.providers.anthropic_adapter import AnthropicMessagesAdapter
from app.adapters.providers.groq_adapter import GroqChatAdapter
from app.adapters.providers.kimi_adapter import KimiChatAdapter
from app.adapters.providers.openai_adapter import OpenAiResponsesAdapter
from app.application.ports.providers import ModelRequest, ModelResponse
from app.application.services.orchestration_service import InvestigationOrchestrator
from app.bootstrap.container import build_container
from app.domain.errors import ProviderError
from app.domain.models import RunMode
from app.domain.providers import AgentRole, ApiProfile, ModelCapabilities, ModelProfile, ProviderId, ProviderProfile
from tests.test_tool_loop import _publish_orders


def _sse(events: list[dict]) -> bytes:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode() + b"data: [DONE]\n\n"


def _model(provider: ProviderId, api: ApiProfile) -> ModelProfile:
    return ModelProfile("m", provider, api, (AgentRole.ANSWER_COMPOSER,), 100_000, 4096,
                        ModelCapabilities(True, True, True, False, False), Decimal("1"), Decimal("2"), "2026-11-25")


REQUEST = ModelRequest("r", "run", AgentRole.ANSWER_COMPOSER, "m", ({"role": "user", "content": "hi"},))


def _drain(stream):
    pieces = []
    while True:
        try:
            pieces.append(next(stream))
        except StopIteration as done:
            return pieces, done.value


class TestAdapterStreams(unittest.TestCase):
    def _transport(self, body: bytes, seen: list):
        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(json.loads(request.content))
            return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
        return httpx.MockTransport(handler)

    def test_chat_completions_stream(self) -> None:
        seen: list = []
        body = _sse([
            {"choices": [{"delta": {"content": "Total "}}]},
            {"choices": [{"delta": {"content": "is 350"}, "finish_reason": "stop"}]},
            {"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 4}},
        ])
        adapter = GroqChatAdapter(transport=self._transport(body, seen))
        profile = ProviderProfile(ProviderId.GROQ, ApiProfile.GROQ_CHAT, "g", "https://api.groq.com/openai/v1")
        pieces, resp = _drain(adapter.stream(REQUEST, profile, _model(ProviderId.GROQ, ApiProfile.GROQ_CHAT), "k"))
        self.assertEqual(pieces, ["Total ", "is 350"])
        self.assertEqual((resp.text, resp.input_tokens, resp.output_tokens), ("Total is 350", 12, 4))
        self.assertTrue(seen[0]["stream"])

    def test_responses_stream(self) -> None:
        body = _sse([
            {"type": "response.output_text.delta", "delta": "Hello"},
            {"type": "response.output_text.delta", "delta": " world"},
            {"type": "response.completed", "response": {"usage": {"input_tokens": 9, "output_tokens": 2}}},
        ])
        adapter = OpenAiResponsesAdapter(transport=self._transport(body, []))
        profile = ProviderProfile(ProviderId.OPENAI, ApiProfile.OPENAI_RESPONSES, "o", "https://api.openai.com/v1")
        pieces, resp = _drain(adapter.stream(REQUEST, profile, _model(ProviderId.OPENAI, ApiProfile.OPENAI_RESPONSES), "k"))
        self.assertEqual("".join(pieces), "Hello world")
        self.assertEqual((resp.input_tokens, resp.output_tokens), (9, 2))

    def test_anthropic_stream(self) -> None:
        body = _sse([
            {"type": "message_start", "message": {"usage": {"input_tokens": 20}}},
            {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Fees "}},
            {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "match."}},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 3}},
        ])
        adapter = AnthropicMessagesAdapter(transport=self._transport(body, []))
        profile = ProviderProfile(ProviderId.ANTHROPIC, ApiProfile.ANTHROPIC_MESSAGES, "a", "https://api.anthropic.com")
        pieces, resp = _drain(adapter.stream(REQUEST, profile, _model(ProviderId.ANTHROPIC, ApiProfile.ANTHROPIC_MESSAGES), "k"))
        self.assertEqual(pieces, ["Fees ", "match."])
        self.assertEqual((resp.finish_reason, resp.input_tokens, resp.output_tokens), ("end_turn", 20, 3))

    def test_streamed_tool_calls_equal_the_plain_reply(self) -> None:
        query = {"operation": "aggregate", "table_id": "orders"}
        raw = json.dumps(query)
        call = {"type": "function_call", "id": "fc_1", "call_id": "c1", "name": "run_query_ir", "arguments": raw}
        usage = {"input_tokens": 9, "output_tokens": 2}
        thought = {"type": "thinking", "thinking": "Sum it.", "signature": "sig"}
        tool_use = {"type": "tool_use", "id": "c1", "name": "run_query_ir", "input": query}
        chat_call = {"id": "c1", "type": "function", "function": {"name": "run_query_ir", "arguments": raw}}
        chat_usage = {"prompt_tokens": 9, "completion_tokens": 2}
        cases = {
            (GroqChatAdapter, ProviderId.GROQ, ApiProfile.GROQ_CHAT): (
                [
                    {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "run_query_ir", "arguments": raw[:9]}}]}}]},
                    {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": raw[9:]}}]}}]},
                    {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
                    {"choices": [], "usage": chat_usage},
                ],
                {"choices": [{"finish_reason": "tool_calls", "message": {"content": None, "tool_calls": [chat_call]}}], "usage": chat_usage},
            ),
            (KimiChatAdapter, ProviderId.KIMI, ApiProfile.KIMI_CHAT): (
                [
                    {"choices": [{"delta": {"reasoning_content": "Sum "}}]},
                    {"choices": [{"delta": {"reasoning_content": "it."}}]},
                    {"choices": [{"delta": {"tool_calls": [{"index": 0, **chat_call}]}, "finish_reason": "tool_calls"}]},
                    {"choices": [], "usage": chat_usage},
                ],
                {
                    "choices": [{"finish_reason": "tool_calls", "message": {"content": "", "reasoning_content": "Sum it.", "tool_calls": [chat_call]}}],
                    "usage": chat_usage,
                },
            ),
            (OpenAiResponsesAdapter, ProviderId.OPENAI, ApiProfile.OPENAI_RESPONSES): (
                [
                    {"type": "response.output_item.done", "output_index": 0, "item": call},
                    {"type": "response.completed", "response": {"status": "completed", "output": [call], "usage": usage}},
                ],
                {"status": "completed", "output": [call], "usage": usage},
            ),
            (AnthropicMessagesAdapter, ProviderId.ANTHROPIC, ApiProfile.ANTHROPIC_MESSAGES): (
                [
                    {"type": "message_start", "message": {"usage": {"input_tokens": 9}}},
                    {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
                    {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "Sum it."}},
                    {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig"}},
                    {"type": "content_block_start", "index": 1, "content_block": {**tool_use, "input": {}}},
                    {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": raw[:9]}},
                    {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": raw[9:]}},
                    {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 2}},
                ],
                {"content": [thought, tool_use], "stop_reason": "tool_use", "usage": usage},
            ),
        }
        for (cls, provider, api), (events, body) in cases.items():
            with self.subTest(adapter=cls.__name__):
                profile, model = ProviderProfile(provider, api, "p", "https://provider.example/v1"), _model(provider, api)
                pieces, streamed = _drain(cls(transport=self._transport(_sse(events), [])).stream(REQUEST, profile, model, "k"))
                plain = cls(transport=httpx.MockTransport(lambda r, b=body: httpx.Response(200, json=b))).invoke(REQUEST, profile, model, "k")
                self.assertEqual(pieces, [])
                self.assertEqual(streamed.tool_calls[0].arguments, query)
                self.assertEqual(streamed, plain)

    def test_a_stream_that_stops_before_its_end_is_a_failure(self) -> None:
        body = f"data: {json.dumps({'choices': [{'delta': {'content': 'Sales were'}}]})}\n\n".encode()
        profile = ProviderProfile(ProviderId.GROQ, ApiProfile.GROQ_CHAT, "g", "https://api.groq.com/openai/v1")
        with self.assertRaises(ProviderError) as ctx:
            _drain(GroqChatAdapter(transport=self._transport(body, [])).stream(REQUEST, profile, _model(ProviderId.GROQ, ApiProfile.GROQ_CHAT), "k"))
        self.assertEqual((ctx.exception.code, ctx.exception.retryable), ("provider_stream_error", True))

    def test_non_streaming_reply_is_reported_as_unsupported(self) -> None:
        adapter = GroqChatAdapter(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"choices": []})))
        profile = ProviderProfile(ProviderId.GROQ, ApiProfile.GROQ_CHAT, "g", "https://api.groq.com/openai/v1")
        with self.assertRaises(ProviderError) as ctx:
            _drain(adapter.stream(REQUEST, profile, _model(ProviderId.GROQ, ApiProfile.GROQ_CHAT), "k"))
        self.assertEqual(ctx.exception.code, "stream_unsupported")

    def test_stream_http_error_is_classified(self) -> None:
        adapter = GroqChatAdapter(transport=httpx.MockTransport(lambda r: httpx.Response(429, text="slow down")))
        profile = ProviderProfile(ProviderId.GROQ, ApiProfile.GROQ_CHAT, "g", "https://api.groq.com/openai/v1")
        with self.assertRaises(ProviderError) as ctx:
            _drain(adapter.stream(REQUEST, profile, _model(ProviderId.GROQ, ApiProfile.GROQ_CHAT), "k"))
        self.assertTrue(ctx.exception.retryable)


class _StreamingGateway:
    provider_id = ProviderId.OPENAI

    def __init__(self, fail_first: bool = False) -> None:
        self.fail_first = fail_first
        self.streams = 0

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        return ModelResponse(provider_id=self.provider_id, model_id=model_profile.model_id, text=f"Executed {request.role.value} step", input_tokens=10, output_tokens=5)

    def stream(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str):
        self.streams += 1
        if self.fail_first and self.streams == 1:
            yield "Broken partial "
            raise ProviderError("dropped", code="provider_transient_error", retryable=True)
        words = ["The", " orders", " total", " is", " grounded."] * 30
        for word in words:
            yield word
        return ModelResponse(provider_id=self.provider_id, model_id=model_profile.model_id, text="".join(words), input_tokens=50, output_tokens=150)


class TestAnswerStreaming(unittest.TestCase):
    def _run(self, gateway: _StreamingGateway, mode: RunMode):
        with tempfile.TemporaryDirectory() as td:
            c = build_container(artifact_root=td)
            c.providers.register(gateway)
            c.routing_service._api_keys[ProviderId.OPENAI] = "test-key"
            events: list = []
            answer = InvestigationOrchestrator(c).execute_local(
                run_id="run_stream", workspace_id="ws1", question="Total?", mode=mode, emit_event=events.append,
                snapshot_id="snap1", snapshot=_publish_orders(c),
            )
        tail = [e for e in events if e.type.value in ("answer.reset", "answer.delta") and e.payload.get("draft_id", "final_answer") == "final_answer"]
        return answer, tail

    def test_the_analysts_and_the_composers_answers_stream_in_batches(self) -> None:
        for mode in (RunMode.QUICK, RunMode.DEEP):
            with self.subTest(mode=mode.value):
                answer, tail = self._run(_StreamingGateway(), mode)
                deltas = [e.payload["text"] for e in tail if e.type.value == "answer.delta"]
                self.assertEqual(tail[0].type.value, "answer.reset")
                self.assertGreater(len(deltas), 2)
                self.assertLess(len(deltas), 150)
                self.assertEqual("".join(deltas).strip(), answer.summary_markdown)

    def test_failed_stream_resets_before_the_retry(self) -> None:
        answer, tail = self._run(_StreamingGateway(fail_first=True), RunMode.QUICK)
        kinds = [e.type.value for e in tail]
        last_reset = len(kinds) - 1 - kinds[::-1].index("answer.reset")
        final_text = "".join(e.payload["text"] for e in tail[last_reset + 1:])
        self.assertNotIn("Broken partial", final_text)
        self.assertEqual(final_text.strip(), answer.summary_markdown)


if __name__ == "__main__":
    unittest.main()
