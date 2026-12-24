from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, DivisionByZero, InvalidOperation
from typing import Any, NamedTuple

from app.application.services.tool_definitions import CALCULATED_PREFIX
from app.application.services.tool_evidence import arithmetic, cell_number
from app.application.services.context_compiler import clip_statement
from app.application.services.text_scan import (
    bold_spans,
    evidence_ids_in,
    has_word,
    line_body_start,
    sentences,
    tighten_spaces,
    tokens,
    without_citations,
)
from app.application.services.verification import written_style
from app.application.services.text_utils import as_data, clean_single_line
from app.application.services.written_numbers import Figure, date_numbers, dates_in, figure_at, lengths_between, numbers_in
from app.domain.models import AnswerFigure, CriterionResult, RunOutcome
from app.domain.skills import SKILLS

MAX_NUMBERS = 150
RESULTS_CHARS = 90_000
CELL_CHARS = 80
QUOTE_CHARS = 160
FINDING_CHARS = 300
MAX_PROBLEMS = 12
MAX_POWER = 15
FOLLOW_UP_LIMIT = 3
FOLLOW_UP_CHARS = 140

NUMBERS_CRITERION = "Every number and statement matches the query results"
ANSWERED_CRITERION = "The whole question is answered"
REVIEW_CRITERION = "A second analyst ran the key queries again and agreed"

_COMPARED = ("difference", "ratio", "percent_change")
_FROM_CELLS = ("cell", "sum", "average", *_COMPARED)


class CheckNotPossible(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Passage:
    text: str
    shown: str
    quote: str
    cited: frozenset[str]
    figures: tuple[int, ...]
    unfilled: tuple[str, ...] = ()

    def names(self, label: str) -> bool:
        return has_word(self.text, label)


class _Cell(NamedTuple):
    item: dict[str, Any]
    row: int
    column: str
    value: Any

    def label(self) -> str:
        cited = f"[{self.item['evidence_id']}]"
        if _calculation(self.item):
            return f"the calculated value {cited}"
        others = {c: v for c, v in zip(self.item["columns"], self.item["rows"][self.row]) if v is not None and c != self.column}
        names = [str(v) for v in others.values() if cell_number(v) is None] or [f"{c} {v}" for c, v in others.items()][:1]
        return f"{clean_single_line(', '.join([*names[:2], self.column]), QUOTE_CHARS)} {cited}"


@dataclass(frozen=True, slots=True)
class Problem:
    quote: str
    finding: str

    def for_writer(self) -> str:
        return f"“{self.quote}”: {self.finding}"

    def for_reader(self) -> str:
        return _without_citations(self.for_writer())


@dataclass(frozen=True, slots=True)
class CheckedAnswer:
    problems: tuple[Problem, ...] = ()
    answered: str = "fully"
    missing: str = ""
    unmet: frozenset[int] = frozenset()
    follow_ups: tuple[str, ...] = ()
    complete: bool = True
    figures: tuple[AnswerFigure, ...] = ()

    def open_points(self) -> list[str]:
        points = [problem.for_writer() for problem in self.problems]
        if self.answered in ("partly", "not_answered"):
            points.append(f"The question is not fully answered yet. Missing: {self.missing or 'an answer to what was asked'}")
        return points


NOT_CHECKED = CheckedAnswer(complete=False)


def _without_citations(text: str) -> str:
    return tighten_spaces(without_citations(text)).strip()


def _calculation(item: dict[str, Any]) -> str:
    operation = str(item.get("operation") or "")
    return operation.removeprefix(CALCULATED_PREFIX) if operation.startswith(CALCULATED_PREFIX) else ""


def _key_columns(item: dict[str, Any]) -> set[str]:
    query = item.get("query_ir") or {}
    return {str(column) for column in (*(query.get("group_by") or ()), query.get("dimension_field")) if column}


def _is_cut_off(item: dict[str, Any]) -> bool:
    return bool(item.get("truncated")) or len(item.get("rows") or ()) < int(item.get("row_count") or 0)


class Draft:
    def __init__(self, markdown: str, evidence: Sequence[dict[str, Any]]) -> None:
        unique = {str(item["evidence_id"]): item for item in evidence if item.get("evidence_id")}
        self.results = {f"E{position}": item for position, item in enumerate(unique.values(), start=1)}
        self._names = {str(item["evidence_id"]): name for name, item in self.results.items()}
        self.figures: list[Figure] = []
        self.styles: list[tuple[str, str]] = []
        self.bold: set[int] = set()
        self.passages: list[Passage] = []
        for line in markdown.splitlines():
            for piece in sentences(line[line_body_start(line) :]):
                if any(c.isalnum() for c in without_citations(piece)):
                    self.passages.append(self._passage(piece))
        self.cited = frozenset(evidence_ids_in(markdown)) & frozenset(self._names)
        self.results_text, self._listed = self._write_results()

    @property
    def needs_check(self) -> bool:
        return bool(self.passages) and bool(self.figures or self.results)

    @property
    def fits(self) -> bool:
        cited = {self._names[evidence_id] for evidence_id in self.cited}
        readable = {name for name in cited if self.results[name].get("rows_withheld") is False}
        return len(self.figures) <= MAX_NUMBERS and readable <= self._listed

    def _passage(self, text: str) -> Passage:
        shown: list[str] = []
        numbers: list[int] = []
        unfilled: list[str] = []
        end = 0
        emphasised = bold_spans(text)
        for token in tokens(text):
            shown.append(text[end : token.start])
            end = token.end
            if token.kind == "sealed":
                name, row, column = self._names.get(token.ids[0], ""), token.row, token.column
                item = self.results.get(name) or {}
                if column in (item.get("columns") or ()) and row < len(item.get("rows") or ()):
                    shown.append(f"[value of {name}.r{row}.{column}]")
                else:
                    unfilled.append(token.text)
                    shown.append("[a value that is in no result]")
            elif token.kind in ("number", "day"):
                self.figures.append(figure_at(text, token.start, token.end))
                self.styles.append(written_style(text, token))
                numbers.append(len(self.figures))
                if any(start <= token.start < stop for start, stop in emphasised):
                    self.bold.add(len(self.figures))
                shown.append(f"[#{len(self.figures)}: {token.text}]")
            else:
                shown.append(f"[{', '.join(self._names.get(found, '?') for found in token.ids)}]")
        shown.append(text[end:])
        return Passage(
            text=text,
            shown="".join(shown).replace("</", "\\u003c/"),
            quote=clean_single_line(_without_citations(text.replace("*", "")), QUOTE_CHARS),
            cited=frozenset(evidence_ids_in(text)),
            figures=tuple(numbers),
            unfilled=tuple(unfilled),
        )

    def _write_results(self) -> tuple[str, frozenset[str]]:
        first = set(self.cited)
        for item in self.results.values():
            if item["evidence_id"] in self.cited:
                first |= {str(used["evidence_id"]) for used in item.get("inputs") or ()}
        blocks: dict[str, str] = {}
        listed: set[str] = set()
        room = RESULTS_CHARS
        for name, item in sorted(self.results.items(), key=lambda pair: pair[1]["evidence_id"] not in first):
            block = self._block(name, item, with_rows=True) if item.get("rows_withheld") is False else ""
            if block and len(block) <= room:
                listed.add(name)
            else:
                block = self._block(name, item, with_rows=False)
            room -= len(block)
            blocks[name] = block
        return "\n".join(blocks[name] for name in self.results), frozenset(listed)

    def _block(self, name: str, item: dict[str, Any], *, with_rows: bool) -> str:
        columns, rows, count = item.get("columns") or [], item.get("rows") or [], int(item.get("row_count") or 0)
        if _calculation(item):
            used = [f"{self._names.get(str(i['evidence_id']), 'an earlier result')}.r{i['row']}.{i['column']}" for i in item.get("inputs") or ()]
            asked = f"{_calculation(item)}({', '.join(used)})"
        else:
            asked = as_data({key: value for key, value in (item.get("query_ir") or {}).items() if key != "purpose" and value not in ([], "", None)})
        counted = f"rows: {count}"
        if item.get("truncated"):
            counted += ", and more that matched were not read"
        if with_rows and len(rows) < count:
            counted += f"; only {len(rows)} are listed here"
        elif rows and not with_rows:
            counted += "; the rows are not shown to you"
        lines = [f'<result id="{name}">', f"query: {asked}", counted]
        if item.get("operation") in SKILLS:
            lines.append(f"how to read it: {SKILLS[item['operation']].guide}")
        if item.get("percent_columns"):
            lines.append(f"fractions of one: {as_data(item['percent_columns'])}")
        if item.get("currencies"):
            lines.append(f"currency: {as_data(item['currencies'])}")
        lines.append(f"columns: {as_data(columns)}")
        if with_rows:
            shown = ([v[:CELL_CHARS] if isinstance(v, str) else v for v in row] for row in rows)
            lines += [f"r{position} {as_data(row)}" for position, row in enumerate(shown)]
        return "\n".join([*lines, "</result>"])

    def cells(self, references: Sequence[str]) -> list[_Cell]:
        found = []
        for reference in references:
            name, row, column = [*reference.strip().split(".", 2), "", ""][:3]
            item = self.results.get(name)
            if item is None or name not in self._listed or column not in item["columns"]:
                raise CheckNotPossible(f"{reference} is not a value in the results")
            rows = range(len(item["rows"])) if row == "all" else [_row_number(row)]
            if any(position >= len(item["rows"]) for position in rows):
                raise CheckNotPossible(f"{reference} is not a value in the results")
            at = item["columns"].index(column)
            found += [_Cell(item, position, column, item["rows"][position][at]) for position in rows]
        return found

    def adds_up_part(self, references: Sequence[str]) -> bool:
        whole = [reference.split(".", 2)[0] for reference in references if reference.split(".", 2)[1:2] == ["all"]]
        return any(name in self.results and _is_cut_off(self.results[name]) for name in whole)

    def counted_rows(self, references: Sequence[str]) -> tuple[int, bool]:
        rows: set[tuple[str, int]] = set()
        whole: set[str] = set()
        for reference in references:
            name, row = [*reference.strip().split(".", 2), ""][:2]
            if name not in self.results:
                raise CheckNotPossible(f"{reference} is not a result")
            if row in ("", "all"):
                whole.add(name)
            else:
                rows.add((name, _row_number(row)))
        count = sum(int(self.results[name].get("row_count") or 0) for name in whole) + sum(name not in whole for name, _ in rows)
        return count, any(self.results[name].get("truncated") for name in whole)

    def names_another_row(self, passage: Passage, cells: Iterable[_Cell]) -> str:
        used: dict[str, set[int]] = {}
        for cell in cells:
            behind = [(cell.item["evidence_id"], cell.row), *((i["evidence_id"], int(i["row"])) for i in cell.item.get("inputs") or ())]
            for evidence_id, row in behind:
                used.setdefault(self._names.get(str(evidence_id), ""), set()).add(row)
        for name, rows in used.items():
            item = self.results[name] if name in self._listed else {"columns": []}
            for at, column in enumerate(item["columns"]):
                is_key = column in _key_columns(item)
                labels = [str(row[at]) if row[at] is not None and (is_key or cell_number(row[at]) is None) else "" for row in item["rows"]]
                own = {labels[row] for row in rows} - {""}
                other = next((label for label in labels if label and label not in own and passage.names(label)), "")
                if own and other and not any(map(passage.names, own)):
                    return f"{other}, but the values named for it belong to {', '.join(sorted(own)[:3])}"
        return ""

    def shows(self, evidence_ids: Iterable[str], figure: Figure, power: int) -> bool:
        items = [self.results[name] for name in map(self._names.get, evidence_ids) if name in self._listed]
        numbers = (cell_number(value) for item in items for row in item["rows"] for value in row)
        scales = (1, 100) if figure.percent else (1,)
        return any(figure.rounds(abs(number) * scale, power) for number in numbers if number is not None for scale in scales)

    def facts(self) -> set[Decimal]:
        known: set[Decimal] = set()
        for name, item in self.results.items():
            query, keys = item.get("query_ir") or {}, _key_columns(item)
            cells = [(c, v) for row in item["rows"] for c, v in zip(item["columns"], row) if v is not None] if name in self._listed else []
            texts = [str(v) for c, v in cells if c in keys or cell_number(v) is None]
            dates = dates_in("\n".join(texts))
            guide = [SKILLS[item["operation"]].guide] if item.get("operation") in SKILLS else []
            known |= numbers_in("\n".join([as_data(query), *map(str, item.get("columns") or ()), *texts, *guide]))
            known |= lengths_between(dates_in(as_data(query))) | lengths_between([min(dates), max(dates)] if dates else [])
        return known


def _row_number(text: str) -> int:
    if not text.removeprefix("r").isdecimal():
        raise CheckNotPossible(f"{text} is not a row")
    return int(text.removeprefix("r"))


@dataclass(frozen=True, slots=True)
class AnswerCheck:
    dataset: str
    question: str
    turns: Sequence[dict[str, str]]
    today: date
    criteria: tuple[str, ...] = ()
    suggest_follow_ups: bool = True

    def message(self, draft: Draft) -> str:
        parts = [self.dataset]
        if self.turns:
            parts.append("\n".join(["<conversation>", *(as_data(turn) for turn in self.turns), "</conversation>"]))
        parts.append(f"<question>\n{self.question}\n</question>")
        parts.append(f"<results>\n{draft.results_text or 'No query was run for this reply.'}\n</results>")
        parts.append("\n".join(["<reply>", *(f"S{n}: {passage.shown}" for n, passage in enumerate(draft.passages, start=1)), "</reply>"]))
        if self.criteria:
            parts.append("\n".join(["<criteria>", *(f"{n}. {text}" for n, text in enumerate(self.criteria, start=1)), "</criteria>"]))
        parts.append(
            f"numbers needs {len(draft.figures)} entries, passages needs {len(draft.passages)}, criteria needs {len(self.criteria)}. "
            f"follow_ups: {f'up to {FOLLOW_UP_LIMIT}' if self.suggest_follow_ups else 'leave it empty'}."
        )
        return "\n\n".join(parts)

    def read(self, report: dict[str, Any], draft: Draft, *, final: bool = False) -> CheckedAnswer:
        try:
            return self._read(report, draft, final)
        except (AttributeError, KeyError, TypeError) as exc:
            raise CheckNotPossible("The report does not have the shape asked for") from exc

    def _read(self, report: dict[str, Any], draft: Draft, final: bool) -> CheckedAnswer:
        entries = {int(entry["number"]): entry for entry in report["numbers"]}
        verdicts = {int(entry["passage"]): entry for entry in report["passages"]}
        left_out = [f"#{n}" for n in range(1, len(draft.figures) + 1) if n not in entries]
        left_out += [f"S{n}" for n in range(1, len(draft.passages) + 1) if n not in verdicts]
        if left_out:
            raise CheckNotPossible(f"The report leaves out {', '.join(left_out)}")
        in_context = numbers_in(self.question) | date_numbers([self.today]) | draft.facts()
        known = in_context | numbers_in(self.dataset)
        problems, doubts = [], []
        linked: list[AnswerFigure] = []
        for position, passage in enumerate(draft.passages, start=1):
            findings = [self._finding(draft, passage, draft.figures[n - 1], entries[n], known) for n in passage.figures]
            linked += [figure for n, finding in zip(passage.figures, findings) if not finding and (figure := _linked(draft, n, entries[n]))]
            findings += [f"{placeholder} names no row and column of a result, so the person would see no value." for placeholder in passage.unfilled]
            if verdicts[position]["verdict"] != "right":
                findings.append(clean_single_line(verdicts[position]["problem"], FINDING_CHARS) or "The results do not support this.")
            found = " ".join(dict.fromkeys(finding for finding in findings if finding))
            if found:
                problems.append(Problem(passage.quote, found))
                doubts += [_overlooked(draft, passage, n, entries[n]) for n in passage.figures]
            else:
                doubts += [_doubt(draft, passage, n, entries[n], in_context) for n in passage.figures]
        if any(doubts) and not final:
            raise CheckNotPossible("; ".join(filter(None, doubts)))
        if report["answered"] == "not_in_data":
            problems[:0] = _stand_ins(draft, entries)
        met = {int(entry["criterion"]) for entry in report["criteria"] if entry["met"]}
        return CheckedAnswer(
            problems=tuple(problems[:MAX_PROBLEMS]),
            answered=str(report["answered"]),
            missing=clean_single_line(report["missing"], FINDING_CHARS),
            unmet=frozenset(range(1, len(self.criteria) + 1)) - met,
            follow_ups=self._next_questions(report["follow_ups"]) if self.suggest_follow_ups else (),
            figures=tuple(linked),
        )

    def _next_questions(self, suggested: list[str]) -> tuple[str, ...]:
        asked = self.question.strip().lower()
        questions = (clip_statement(clean_single_line(item), FOLLOW_UP_CHARS) for item in suggested if item.strip().lower() != asked)
        return tuple(dict.fromkeys(question for question in questions if question))[:FOLLOW_UP_LIMIT]

    def _finding(self, draft: Draft, passage: Passage, figure: Figure, entry: dict[str, Any], known: set[Decimal]) -> str:
        source = entry["source"]
        if source in _FROM_CELLS:
            return _compare(draft, passage, figure, entry)
        if source == "row_count":
            count, cut_off = draft.counted_rows(entry["cells"])
            if cut_off and entry["reads"] != "at_least":
                return f"The list was cut off at {count:,} rows, so {figure.text} is not the full number."
            return _mismatch(figure, _Fact("the number of rows", Decimal(count)), 0, entry["reads"])
        if source == "earlier":
            if not draft.results and figure.is_among(numbers_in("\n".join(str(turn.get("answer", "")) for turn in self.turns))):
                return ""
            return f"No result of this reply shows {figure.text}; it comes from an earlier answer."
        if source == "nothing":
            return f"No result shows {figure.text} for this."
        if figure.is_among(known) or (source == "name" and figure.in_word and not entry["power_of_ten"]):
            return ""
        return f"Neither the results nor the question mention {figure.text}."


def _stand_ins(draft: Draft, entries: dict[int, dict[str, Any]]) -> list[Problem]:
    given = [draft.figures[number - 1].text for number, entry in sorted(entries.items()) if entry["source"] in (*_FROM_CELLS, "row_count")]
    if not given or not draft.passages:
        return []
    return [
        Problem(
            draft.passages[0].quote,
            f"The data can't answer what was asked, yet the reply gives {', '.join(given)} from other results, which reads as the answer. "
            "Say what is missing and offer the closest question the data can answer, without its figures; the person can ask it next.",
        )
    ]


def _linked(draft: Draft, number: int, entry: dict[str, Any]) -> AnswerFigure | None:
    if entry["source"] != "cell" or len(entry["cells"]) != 1:
        return None
    cell = draft.cells(entry["cells"])[0]
    value = cell_number(cell.value)
    if value is None:
        return None
    style, tail = draft.styles[number - 1]
    power = int(entry["power_of_ten"])
    return AnswerFigure(
        text=style + (tail if power else ""),
        evidence_id=str(cell.item["evidence_id"]),
        row=cell.row,
        column=cell.column,
        value=str(value),
        power=power,
        bold=number in draft.bold,
    )


def _doubt(draft: Draft, passage: Passage, number: int, entry: dict[str, Any], in_context: set[Decimal]) -> str:
    source, figure = entry["source"], draft.figures[number - 1]
    if source in _FROM_CELLS:
        other = draft.names_another_row(passage, draft.cells(entry["cells"]))
        return f"#{number} stands in a passage about {other}" if other else ""
    if source in ("period", "question") and draft.results and not figure.is_among(in_context):
        return f"#{number} is given as {source}, but no query and no question covers {figure.text}"
    return ""


def _overlooked(draft: Draft, passage: Passage, number: int, entry: dict[str, Any]) -> str:
    if entry["source"] != "nothing" or not draft.shows(passage.cited, draft.figures[number - 1], int(entry["power_of_ten"])):
        return ""
    return f"#{number} is given as nothing. Look at the result cited next to it and name the value its words are about, even if that value is another one"


@dataclass(frozen=True, slots=True)
class _Fact:
    label: str
    value: Decimal
    kind: str = ""
    percent: bool = False
    has_direction: bool = False

    def values(self) -> list[Decimal]:
        if not self.percent or self.kind == "percent_change":
            return [self.value]
        return [self.value * 100] if self.kind == "ratio" else [self.value, self.value * 100]

    def __str__(self) -> str:
        text = f"{self.values()[0]:,.4f}".rstrip("0").rstrip(".")
        return f"{self.label} is {text}{'%' if self.percent else ''}"


def _compare(draft: Draft, passage: Passage, figure: Figure, entry: dict[str, Any]) -> str:
    source, power = entry["source"], int(entry["power_of_ten"])
    cells, baseline = draft.cells(entry["cells"]), draft.cells(entry["baseline"])
    if not cells or bool(baseline) != (source in _COMPARED) or not 0 <= power <= MAX_POWER:
        raise CheckNotPossible(f"The entry for {figure.text} does not say which values it stands for")
    if source != "cell" and draft.adds_up_part([*entry["cells"], *entry["baseline"]]):
        return f"{figure.text} covers only part of the rows, because the list it adds up was cut off."
    used = [*cells, *baseline]
    within = {str(cell.item["evidence_id"]) for cell in used}
    within |= {str(earlier["evidence_id"]) for cell in used for earlier in cell.item.get("inputs") or ()}
    if passage.cited and not passage.cited & within and not draft.shows(passage.cited, figure, power):
        return f"{figure.text} is in {' '.join(f'[{found}]' for found in sorted(within))}, not in the result cited next to it."
    if source == "cell":
        return " ".join(filter(None, (_compare_cell(figure, cell, entry, power) for cell in cells)))
    percent = figure.percent or bool(entry["percent"])
    named = ", ".join(dict.fromkeys(cell.label() for cell in used[:3]))
    fact = _Fact(f"the {source.replace('_', ' ')} worked out from {named}", _worked_out(source, cells, baseline), source, percent, source in _COMPARED)
    return _mismatch(figure, fact, power, entry["reads"])


def _compare_cell(figure: Figure, cell: _Cell, entry: dict[str, Any], power: int) -> str:
    number, kind = cell_number(cell.value), _calculation(cell.item)
    if number is None:
        return "" if figure.is_among(numbers_in(str(cell.value))) else f"{figure.text} does not match: {cell.label()} is {cell.value}."
    fact = _Fact(cell.label(), number, kind, figure.percent or bool(entry["percent"]), kind == "percent_change")
    return _mismatch(figure, fact, power, entry["reads"])


def _worked_out(source: str, cells: Sequence[_Cell], baseline: Sequence[_Cell]) -> Decimal:
    numbers = [cell_number(cell.value) for cell in cells]
    compared = [cell_number(cell.value) for cell in baseline]
    known = [number for number in numbers if number is not None]
    if len(known) < len(numbers) or None in compared:
        raise CheckNotPossible(f"The {source} needs numbers only")
    total = sum(known, Decimal(0))
    if source not in _COMPARED:
        return total / len(known) if source == "average" else total
    try:
        return arithmetic(source, [total, sum((number for number in compared if number is not None), Decimal(0))])
    except (DivisionByZero, InvalidOperation) as exc:
        raise CheckNotPossible(f"The {source} divides by zero") from exc


def _times_apart(one: Decimal, other: Decimal) -> Decimal:
    small, large = sorted((abs(one), abs(other)))
    return large / small if small else large


def _keeps_limit(figure: Figure, size: Decimal, power: int, reads: str) -> bool:
    limits = [(-value if figure.minus else value).scaleb(power) for value, _ in figure.readings]
    limit = min(limits, key=lambda one: _times_apart(one, size))
    return size >= limit if reads == "at_least" else size <= limit


def _mismatch(figure: Figure, fact: _Fact, power: int, reads: str) -> str:
    values = fact.values()
    if not figure.readings:
        return f"{figure.text} is not a number that can be compared with {fact}."
    if reads in ("at_least", "at_most"):
        if any(_keeps_limit(figure, value if figure.minus else abs(value), power, reads) for value in values):
            return ""
        return f"{fact}, which is not {'above' if reads == 'at_least' else 'below'} {figure.text}."
    if not any(figure.rounds(abs(value), power) for value in values):
        return f"{figure.text} does not match: {fact}."
    signed = figure.minus or figure.bracketed or reads == "fall" or fact.kind == "difference"
    if fact.value < 0 and (reads == "rise" or not signed):
        return f"{figure.text} reads as if it were above zero, but {fact}."
    if fact.value > 0 and (figure.minus or (reads == "fall" and fact.has_direction)):
        return f"{figure.text} reads as if it were below zero, but {fact}."
    return ""


def conclude(
    checked: CheckedAnswer | None,
    *,
    cited: Sequence[str] = (),
    used_data: bool = False,
    criteria: Sequence[str] = (),
    review: str | None = None,
    contradicted: bool = False,
    incomplete: bool = False,
) -> tuple[RunOutcome, tuple[CriterionResult, ...]]:
    if checked is None:
        return RunOutcome.PARTIAL_SUCCESS if incomplete else RunOutcome.ANSWERED, ()
    ids = tuple(cited)
    results = []
    if not checked.complete:
        results.append(CriterionResult(NUMBERS_CRITERION, "blocked", ids, "The check could not be completed this time"))
    elif checked.problems:
        results.append(CriterionResult(NUMBERS_CRITERION, "failed", ids, "What does not match is listed under the answer"))
    else:
        results.append(CriterionResult(NUMBERS_CRITERION, "verified", ids))
    if checked.complete:
        results.append(CriterionResult(ANSWERED_CRITERION, "verified" if checked.answered == "fully" else "unmet", ids, checked.missing))
        results += [CriterionResult(text, "unmet" if n in checked.unmet else "verified", ids) for n, text in enumerate(criteria, start=1)]
    if review is not None:
        results.append(CriterionResult(REVIEW_CRITERION, review))
    if checked.problems or contradicted:
        outcome = RunOutcome.NEEDS_REVIEW
    elif not checked.complete:
        outcome = RunOutcome.UNCHECKED
    elif checked.answered == "not_in_data":
        outcome = RunOutcome.INSUFFICIENT_DATA
    elif incomplete or any(result.status == "unmet" for result in results):
        outcome = RunOutcome.PARTIAL_SUCCESS
    else:
        outcome = RunOutcome.SUCCESS if used_data else RunOutcome.ANSWERED
    return outcome, () if outcome == RunOutcome.ANSWERED else tuple(results)


def correction_request(checked: CheckedAnswer) -> str:
    points = "\n".join(f"- {point}" for point in checked.open_points()).replace("<", "\\u003c")
    return (
        "Your reply was checked against the results before the person relies on it. These points need work:\n"
        f"<check>\n{points}\n</check>\n"
        "Look at the results again, and run another query where one is needed. Then write the whole reply again, corrected, the way you "
        "would have written it the first time. Keep what was right, and say nothing about this check."
    )
