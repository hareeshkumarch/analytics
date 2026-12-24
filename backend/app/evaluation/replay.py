import hashlib
import json
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.adapters.orchestration.structured_schemas import ANSWER_CHECK_SCHEMA
from app.application.ports.providers import ModelRequest, ModelResponse, ToolCallResult
from app.domain.providers import ModelProfile, ProviderProfile
from app.evaluation.players import PLAYER_PROVIDER, Seat, _content, asked_question

SHOWN_CHARS = 2_000
PARTS = ("instructions", "tools", "conversation")
VOLATILE_KEYS = frozenset({"freshness"})


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


def call_key(request: ModelRequest) -> str:
    brief = _content(request.messages[1]) if len(request.messages) > 1 else ""
    earlier = brief.partition("<conversation>")[2].partition("</conversation>")[0].strip()
    return _digest([request.role.value, earlier, asked_question(request)])


def _steady(message: dict[str, Any]) -> list[Any]:
    calls = [[call.get("name") or call.get("function", {}).get("name"), call.get("arguments") or call.get("function", {}).get("arguments")] for call in message.get("tool_calls") or ()]
    if message.get("role") != "tool":
        return [message.get("role"), _content(message), calls]
    try:
        result = json.loads(_content(message))
    except json.JSONDecodeError:
        return ["tool", _content(message)]
    return ["tool", {key: value for key, value in result.items() if key not in VOLATILE_KEYS} if isinstance(result, dict) else result]


def fingerprint(request: ModelRequest) -> dict[str, str]:
    return {
        "instructions": _digest([_content(m) for m in request.messages if m.get("role") == "system"]),
        "tools": _digest([[tool.name, tool.description, tool.parameters_schema] for tool in request.tools or ()]),
        "conversation": _digest([_steady(m) for m in request.messages if m.get("role") != "system"]),
    }


def evidence_ids(request: ModelRequest) -> list[str]:
    found = []
    for message in request.messages:
        if message.get("role") == "tool":
            try:
                result = json.loads(_content(message))
            except json.JSONDecodeError:
                continue
            if isinstance(result, dict) and isinstance(result.get("evidence_id"), str):
                found.append(result["evidence_id"])
    return found


def _response_record(response: ModelResponse) -> dict[str, Any]:
    return {
        "text": response.text,
        "tool_calls": [{"name": call.tool_name, "arguments": call.arguments} for call in response.tool_calls],
        "structured_output": response.structured_output,
        "input_tokens": response.input_tokens,
        "output_tokens": response.output_tokens,
    }


@dataclass
class RecordingSeat(Seat):
    inner: Seat
    path: Path
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        response = self.inner.invoke(request, provider_profile, model_profile, api_key)
        line = {
            "key": call_key(request),
            "role": request.role.value,
            "question": asked_question(request),
            "request": fingerprint(request),
            "evidence_ids": evidence_ids(request),
            "last_message": _content(request.messages[-1])[:SHOWN_CHARS] if request.messages else "",
            "response": _response_record(response),
        }
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as out:
                out.write(json.dumps(line, default=str) + "\n")
        return response


@dataclass(frozen=True, slots=True)
class Divergence:
    question: str
    role: str
    call: int
    changed: tuple[str, ...]


@dataclass
class ReplaySeat(Seat):
    path: Path
    _queued: dict[tuple[str, str], list[dict[str, Any]]] = field(default_factory=dict)
    _served: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    divergences: list[Divergence] = field(default_factory=list)
    calls: int = 0
    cases: frozenset[str] = frozenset()
    renamed: dict[str, str] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def __post_init__(self) -> None:
        queued: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for line in self.path.read_text(encoding="utf-8").splitlines():
            record = json.loads(line) if line.strip() else {}
            if "cases" in record:
                self.cases = frozenset(record["cases"])
            elif record:
                queued[(record["role"], record["question"])].append(record)
        self._queued = dict(queued)

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        key = call_key(request)
        with self._lock:
            waiting = self._queued.get((request.role.value, asked_question(request))) or []
            if not waiting:
                raise RuntimeError(f"The recording has no more replies for {request.role.value} on {asked_question(request)!r}")
            record = waiting.pop(next((at for at, found in enumerate(waiting) if found["key"] == key), 0))
            number = self._served[key]
            self._served[key] += 1
            self.calls += 1
            now = fingerprint(request)
            changed = tuple(part for part in PARTS if record["request"][part] != now[part])
            if changed:
                self.divergences.append(Divergence(record["question"], record["role"], number, changed))
            self.renamed |= {old: new for old, new in zip(record.get("evidence_ids") or (), evidence_ids(request)) if old != new}
        if request.structured_schema == ANSWER_CHECK_SCHEMA:
            return super().invoke(request, provider_profile, model_profile, api_key)
        reply = json.loads(self._renamed(json.dumps(record["response"])))
        return ModelResponse(
            PLAYER_PROVIDER,
            model_profile.model_id,
            text=str(reply["text"]),
            tool_calls=tuple(ToolCallResult(f"call_{number}_{at}", str(call["name"]), dict(call["arguments"])) for at, call in enumerate(reply["tool_calls"])),
            structured_output=reply["structured_output"],
            input_tokens=int(reply["input_tokens"]),
            output_tokens=int(reply["output_tokens"]),
        )

    def _renamed(self, text: str) -> str:
        for old, new in self.renamed.items():
            text = text.replace(old, new)
        return text

    def unused(self) -> int:
        return sum(len(waiting) for waiting in self._queued.values())

    def summary(self) -> dict[str, Any]:
        return merged_summary([self])


def merged_summary(replays: list[ReplaySeat]) -> dict[str, Any]:
    return {
        "recording": ", ".join(replay.path.name for replay in replays),
        "calls": sum(replay.calls for replay in replays),
        "unused_replies": sum(replay.unused() for replay in replays),
        "changed_requests": [
            {"question": d.question, "role": d.role, "call": d.call, "changed": list(d.changed)} for replay in replays for d in replay.divergences
        ],
    }
