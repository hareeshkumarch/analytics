import json
import time
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

from app.adapters.orchestration.structured_schemas import ANSWER_CHECK_SCHEMA
from app.application.ports.providers import ModelRequest, ModelResponse, ToolCallResult
from app.application.services.verification import figure_match, stated_figure
from app.domain.providers import ModelProfile, ProviderId, ProviderProfile
from app.application.services.written_numbers import numbers_in
from app.evaluation.grading import MONTHS, normal, period_numbers

QUESTION_OPEN, QUESTION_CLOSE = "<question>\n", "\n</question>"
RESULT_OPEN = '<result id="'
PERCENT_SIGNS = ("%", "％", "٪")
POINT_WORDS = ("point", "points")
READING_GUIDE = "how to read it: "
PLAYER_PROVIDER = ProviderId.OPENAI
MAX_MONTH_DAY = 31
YEAR_DIGITS = 4


def _content(message: dict[str, Any]) -> str:
    return str(message.get("content") or "")


def asked_question(request: ModelRequest) -> str:
    asked = [_content(m) for m in request.messages if m.get("role") == "user" and QUESTION_OPEN in _content(m)]
    return asked[-1].rpartition(QUESTION_OPEN)[2].partition(QUESTION_CLOSE)[0].strip() if asked else ""


def tool_results(request: ModelRequest) -> list[dict[str, Any]]:
    found = []
    for message in request.messages:
        if message.get("role") == "tool":
            try:
                found.append(json.loads(_content(message)))
            except json.JSONDecodeError:
                found.append({"status": "unreadable", "message": _content(message)})
    return found


@dataclass(frozen=True, slots=True)
class Listed:
    name: str
    count: int
    columns: list[str]
    rows: list[list[Any]]
    guide: str = ""


def _listed_results(prompt: str) -> list[Listed]:
    listed = []
    for chunk in prompt.split(RESULT_OPEN)[1:]:
        name, _, body = chunk.partition('">\n')
        count = 0
        columns: list[str] = []
        rows: list[list[Any]] = []
        guide = ""
        for line in body.partition("</result>")[0].splitlines():
            head, _, rest = line.partition(" ")
            if head == "rows:":
                count = int(rest.partition(";")[0])
            elif line.startswith(READING_GUIDE):
                guide = line.removeprefix(READING_GUIDE)
            elif head == "columns:":
                columns = json.loads(rest)
            elif head[:1] == "r" and head[1:].isdecimal():
                rows.append(json.loads(rest))
        listed.append(Listed(name, count, columns, rows, guide))
    return listed


@dataclass(frozen=True, slots=True)
class Mark:
    number: int
    text: str
    percent: bool
    in_word: bool
    dated: bool
    line: str

    @property
    def in_points(self) -> bool:
        words = ("".join(c for c in word if c.isalpha()).casefold() for word in self.line.split())
        return not self.percent and any(word in POINT_WORDS for word in words)

    def cited_first(self, listed: list[Listed]) -> list[Listed]:
        return sorted(listed, key=lambda result: f"[{result.name}]" not in self.line)


def _beside_month(text: str, before: str, after: str) -> bool:
    number = normal(text)
    if not isinstance(number, Decimal) or not (1 <= number <= MAX_MONTH_DAY or YEAR_DIGITS == len(text)):
        return False
    words = [word.casefold() for word in before.split()[-1:]] + ["".join(c for c in word if c.isalpha()).casefold() for word in after.split()[:1]]
    return any(word in MONTHS for word in words)


def _marked_numbers(reply: str) -> list[Mark]:
    marks = []
    at = reply.find("[#")
    while at >= 0:
        number, colon, rest = reply[at + 2 :].partition(": ")
        text, closed, after = rest.partition("]")
        if colon and closed and number.isdecimal():
            line = reply[reply.rfind("\n", 0, at) + 1 :].partition("\n")[0]
            marks.append(Mark(int(number), text, after[:1] in PERCENT_SIGNS, reply[at - 1 : at].isalpha(), _beside_month(text, reply[:at], after), line))
        at = reply.find("[#", at + 2)
    return marks


def _unmarked(reply: str) -> str:
    pieces = []
    at = 0
    start = reply.find("[#")
    while start >= 0:
        number, colon, rest = reply[start + 2 :].partition(": ")
        text, closed, _ = rest.partition("]")
        if colon and closed and number.isdecimal():
            pieces += [reply[at:start], text]
            at = start + 5 + len(number) + len(text)
        start = reply.find("[#", start + 2)
    return "".join([*pieces, reply[at:]])


def _numbered_lines(text: str, prefix: str, separator: str) -> list[int]:
    found = []
    for line in text.splitlines():
        head, mark, _ = line.partition(separator)
        if mark and head.startswith(prefix) and head[len(prefix) :].isdecimal():
            found.append(int(head[len(prefix) :]))
    return found


def _written_number(value: str) -> bool:
    number = normal(value)
    return isinstance(number, Decimal) and str(number) == value


def _is_label(text: str, listed: list[Listed]) -> bool:
    return any(isinstance(value, str) and not _written_number(value) and value == text for result in listed for row in result.rows for value in row)


def _from_cell(text: str, listed: list[Listed]) -> dict[str, Any] | None:
    figure = stated_figure(text)
    for result in listed:
        for index, row in enumerate(result.rows):
            for column, value in zip(result.columns, row):
                number = normal(value)
                if figure is not None and isinstance(number, Decimal) and figure_match(figure, number) is not None:
                    fell = number < 0 and not figure.sign
                    return {"source": "cell", "cells": [f"{result.name}.r{index}.{column}"], "reads": "fall" if fell else "value"}
    return None


def _source(mark: Mark, listed: list[Listed], context: set[Decimal]) -> dict[str, Any]:
    if mark.in_word or _is_label(mark.text, listed):
        return {"source": "name", "cells": []}
    if mark.dated:
        return {"source": "period", "cells": []}
    if found := _from_cell(mark.text + ("%" if mark.percent else ""), mark.cited_first(listed)):
        return found
    plain = normal(mark.text)
    if isinstance(plain, str) or (isinstance(plain, Decimal) and plain in context):
        return {"source": "period", "cells": []}
    counted = next((result.name for result in listed if isinstance(plain, Decimal) and plain == result.count), "")
    if counted:
        return {"source": "row_count", "cells": [counted]}
    if any(plain in numbers_in(result.guide) for result in listed):
        return {"source": "dataset", "cells": []}
    if mark.in_points and (found := _from_cell(f"{mark.text}%", mark.cited_first(listed))):
        return {**found, "percent": True}
    return {"source": "nothing", "cells": []}


def check_by_cells(prompt: str) -> dict[str, Any]:
    reply = prompt.partition("<reply>")[2].partition("</reply>")[0]
    question = prompt.partition("<question>")[2].partition("</question>")[0]
    listed = _listed_results(prompt)
    context = numbers_in(question) | period_numbers(_unmarked(reply))
    numbers = [
        {"number": mark.number, "percent": mark.percent, "reads": "value", **_source(mark, listed, context), "baseline": [], "power_of_ten": 0}
        for mark in _marked_numbers(reply)
    ]
    criteria = prompt.partition("<criteria>")[2].partition("</criteria>")[0]
    return {
        "numbers": numbers,
        "passages": [{"passage": n, "verdict": "right", "problem": ""} for n in _numbered_lines(reply, "S", ": ")],
        "answered": "fully",
        "missing": "",
        "criteria": [{"criterion": n, "met": True} for n in _numbered_lines(criteria, "", ". ")],
        "follow_ups": [],
    }


class Seat:
    provider_id = PLAYER_PROVIDER

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        if request.structured_schema == ANSWER_CHECK_SCHEMA:
            report = check_by_cells(_content(request.messages[-1]))
            return ModelResponse(self.provider_id, model_profile.model_id, text="", structured_output=report, input_tokens=1, output_tokens=1)
        if request.structured_schema is not None:
            raise RuntimeError(f"The evaluation seat has no player for the structured reply asked of {request.role}")
        text, calls = self.play(request)
        tool_calls = tuple(ToolCallResult(f"call_{uuid.uuid4().hex[:8]}", name, arguments) for name, arguments in calls)
        return ModelResponse(self.provider_id, model_profile.model_id, text=text, tool_calls=tool_calls, input_tokens=1, output_tokens=1)

    def play(self, request: ModelRequest) -> tuple[str, list[tuple[str, dict[str, Any]]]]:
        raise NotImplementedError


Results = list[dict[str, Any]]


@dataclass(frozen=True, slots=True)
class Play:
    rounds: tuple[Callable[[Results], list[tuple[str, dict[str, Any]]]], ...]
    answer: Callable[[Results], str]


@dataclass
class ScriptedSeat(Seat):
    plays: dict[str, Play]
    played: list[str] = field(default_factory=list)

    def play(self, request: ModelRequest) -> tuple[str, list[tuple[str, dict[str, Any]]]]:
        question = asked_question(request)
        script = self.plays.get(question)
        if script is None:
            raise RuntimeError(f"No scripted play for the question {question!r}")
        results = tool_results(request)
        done = sum(1 for message in request.messages if message.get("role") == "assistant" and message.get("tool_calls"))
        self.played.append(question)
        if done < len(script.rounds):
            return "", script.rounds[done](results)
        return script.answer(results), []


@dataclass
class BridgeSeat(Seat):
    root: Path
    timeout_seconds: float = 3600.0
    poll_seconds: float = 0.5

    def play(self, request: ModelRequest) -> tuple[str, list[tuple[str, dict[str, Any]]]]:
        asks, answers = self.root / "asks", self.root / "answers"
        asks.mkdir(parents=True, exist_ok=True)
        answers.mkdir(parents=True, exist_ok=True)
        steps = sum(1 for message in request.messages if message.get("role") == "assistant")
        key = f"{request.run_id}-{request.role.value}-{steps:02d}-{request.request_id}"
        conversation = _content(request.messages[1]).partition("<conversation>")[2].partition("</conversation>")[0] if len(request.messages) > 1 else ""
        ask = {
            "key": key,
            "role": request.role.value,
            "question": asked_question(request),
            "conversation": conversation.strip(),
            "instructions": _content(request.messages[0]) if request.messages else "",
            "brief": _content(request.messages[1]) if len(request.messages) > 1 else "",
            "tools": [{"name": tool.name, "description": tool.description, "parameters": tool.parameters_schema} for tool in request.tools or ()],
            "turns": [
                {"role": m.get("role"), "content": _content(m), "tool_calls": m.get("tool_calls") or []}
                for m in request.messages[2:]
            ],
        }
        (asks / f"{key}.json").write_text(json.dumps(ask, indent=1, default=str), encoding="utf-8")
        answer = answers / f"{key}.json"
        deadline = time.monotonic() + self.timeout_seconds
        while not answer.exists():
            if time.monotonic() > deadline:
                raise TimeoutError(f"No answer for {key}")
            time.sleep(self.poll_seconds)
        reply = json.loads(answer.read_text(encoding="utf-8"))
        return str(reply.get("text") or ""), [(str(call["name"]), dict(call["arguments"])) for call in reply.get("tool_calls") or ()]
