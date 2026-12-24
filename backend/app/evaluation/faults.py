import argparse
import json
import sys
import tempfile
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest import mock

from app.adapters.query import link_shape, series_shape, skill_sql, sqlglot_compiler
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.adapters.orchestration.structured_schemas import ANSWER_CHECK_SCHEMA
from app.application.ports.providers import ModelRequest, ModelResponse
from app.application.services import analytics_tools, answer_check
from app.application.services.answer_check import AnswerCheck
from app.domain.query_ir import FunnelQueryIR, QueryIR
from app.domain.query_parts import AggregateFunction, FilterOperator, FilterPredicate
from app.domain.skill_ir import AdjustedEffectsQueryIR, CompareGroupsQueryIR, RfmSegmentsQueryIR, TimeBetweenQueryIR, WhatIfQueryIR
from app.evaluation.case_types import Case
from app.evaluation.cases import build_cases
from app.evaluation.grading import UNCHECKED_OUTCOMES, normal
from app.domain.providers import ModelProfile, ProviderProfile
from app.evaluation.players import Play, ScriptedSeat, _content, _listed_results
from app.evaluation.play_parts import cite, figure, raw
from app.evaluation.plays import scripted_plays
from app.evaluation.suite import DEFAULT_REPORT_DIR, TrialRecord, _client, run_suite
from app.evaluation.warehouse import SEED, Warehouse, build_warehouse

MISQUOTE_FACTOR = Decimal("1.1")
MISQUOTED = ("enum_completed_revenue_2025", "copied_partner_payouts_2025")


@dataclass(frozen=True, slots=True)
class Fault:
    name: str
    part: str
    breaks: str
    inject: Callable[[], AbstractContextManager[Any]]


@dataclass(frozen=True, slots=True)
class Probe:
    case: Case
    play: Play
    names_a_cell: bool


@dataclass
class ProbingSeat(ScriptedSeat):
    misreads: frozenset[str] = field(default_factory=frozenset)

    def invoke(self, request: ModelRequest, provider_profile: ProviderProfile, model_profile: ModelProfile, api_key: str) -> ModelResponse:
        response = super().invoke(request, provider_profile, model_profile, api_key)
        prompt = _content(request.messages[-1]) if request.structured_schema == ANSWER_CHECK_SCHEMA else ""
        if prompt.partition("<question>")[2].partition("</question>")[0].strip() not in self.misreads:
            return response
        report = response.structured_output or {}
        cell = next(
            f"{result.name}.r0.{column}"
            for result in _listed_results(prompt)
            for column, value in zip(result.columns, result.rows[0])
            if isinstance(normal(value), Decimal)
        )
        numbers = [{**entry, "source": "cell", "cells": [cell]} if entry["source"] == "nothing" else entry for entry in report["numbers"]]
        return replace(response, structured_output={**report, "numbers": numbers})


@dataclass(frozen=True, slots=True)
class FaultResult:
    fault: str
    part: str
    breaks: str
    failed_cases: tuple[str, ...]
    unflagged_probes: tuple[str, ...]

    @property
    def caught(self) -> bool:
        return bool(self.failed_cases or self.unflagged_probes)


def _wrapped(owner: Any, name: str, change: Callable[[Callable[..., Any]], Callable[..., Any]]) -> Callable[[], AbstractContextManager[Any]]:
    return lambda: mock.patch.object(owner, name, change(getattr(owner, name)))


def _replaced(owner: Any, name: str, value: Any) -> Callable[[], AbstractContextManager[Any]]:
    return lambda: mock.patch.object(owner, name, value)


def _without_distinct_rows(source: Callable[..., Any]) -> Callable[..., Any]:
    def run(self: Any, ir: Any, schemas: Any) -> Any:
        return source(self, replace(ir, distinct_rows=False) if getattr(ir, "distinct_rows", False) else ir, schemas)

    return run


def _distinct_as_rows(expr: Callable[..., Any]) -> Callable[..., Any]:
    def run(self: Any, func: AggregateFunction, col_sql: str, alias: str) -> Any:
        return expr(self, AggregateFunction.COUNT if func == AggregateFunction.COUNT_DISTINCT else func, col_sql, alias)

    return run


def _asked_as(change: Callable[[QueryIR], QueryIR]) -> Callable[[], AbstractContextManager[Any]]:
    def changed(compile_ir: Callable[..., Any]) -> Callable[..., Any]:
        return lambda self, ir, *args, **kwargs: compile_ir(self, change(ir), *args, **kwargs)

    return _wrapped(SqlGlotQueryCompiler, "compile", changed)


def _funnel_without_window(ir: QueryIR) -> QueryIR:
    return replace(ir, within_days=0) if isinstance(ir, FunnelQueryIR) else ir


def _rows_as_people(ir: QueryIR) -> QueryIR:
    return replace(ir, entity_field="") if isinstance(ir, CompareGroupsQueryIR) else ir


def _lines_as_orders(ir: QueryIR) -> QueryIR:
    return replace(ir, order_field="") if isinstance(ir, (RfmSegmentsQueryIR, TimeBetweenQueryIR)) else ir


def _finished_only(ir: QueryIR) -> QueryIR:
    if not isinstance(ir, TimeBetweenQueryIR) or not ir.end_date_field:
        return ir
    return replace(ir, filters=(*ir.filters, FilterPredicate(ir.end_date_field, FilterOperator.IS_NOT_NULL)))


def _one_factor(ir: QueryIR) -> QueryIR:
    return replace(ir, factors=ir.factors[:1]) if isinstance(ir, AdjustedEffectsQueryIR) else ir


def _volume_as_rate(ir: QueryIR) -> QueryIR:
    return replace(ir, changes=tuple(replace(change, driver="rate") for change in ir.changes)) if isinstance(ir, WhatIfQueryIR) else ir


def _same_period_only(lined_up: Callable[..., Any]) -> Callable[..., Any]:
    return lambda first, second, _delay=0: lined_up(first, second)


def _newcomers_followed_in_full(lifetime_value: Callable[..., str]) -> Callable[..., str]:
    return lambda ir, scope: lifetime_value(ir, scope).replace("LEAST(followed,", "GREATEST(followed,")


def _forecast_without_latest(forecast: Callable[..., Any]) -> Callable[..., Any]:
    return lambda values, horizon, season: forecast(list(values)[:-1], horizon, season)


def _unsourced_trusted(finding: Callable[..., str]) -> Callable[..., str]:
    def run(self: Any, draft: Any, passage: Any, stated: Any, entry: dict[str, Any], known: Any) -> str:
        return "" if entry["source"] == "nothing" else finding(self, draft, passage, stated, entry, known)

    return run


def _first_row_only(rows: Callable[..., Any]) -> Callable[..., Any]:
    return lambda ir, result, max_rows: rows(ir, result, max_rows)[:1]


FAULTS = (
    Fault("filters_dropped", "compiler", "Every filter is left out of the SQL.", _replaced(SqlGlotQueryCompiler, "_compile_filters", lambda *_: "")),
    Fault("copied_rows_kept", "compiler", "distinct_rows is ignored, so copied rows count twice.", _wrapped(SqlGlotQueryCompiler, "_source", _without_distinct_rows)),
    Fault("whole_day_has_no_length", "compiler", "A whole-day filter ends where it starts.", _replaced(sqlglot_compiler, "day_after", lambda day, _label: day)),
    Fault("distinct_counts_rows", "compiler", "count_distinct counts every row.", _wrapped(SqlGlotQueryCompiler, "_compile_agg_expr", _distinct_as_rows)),
    Fault("empty_periods_blank", "compiler", "A period with no rows reads as blank, not zero.", _replaced(sqlglot_compiler, "_EMPTY_PERIOD_IS_ZERO", ())),
    Fault("cohort_bounds_ignored", "compiler", "Cohorts outside cohorts_from and cohorts_to are kept.", _replaced(SqlGlotQueryCompiler, "_cohort_bounds", staticmethod(lambda *_: ""))),
    Fault("funnel_window_ignored", "compiler", "A funnel step counts however late it came.", _asked_as(_funnel_without_window)),
    Fault("rows_counted_as_people", "skills", "A test between groups counts every visit as another person.", _asked_as(_rows_as_people)),
    Fault("lines_counted_as_orders", "skills", "Every order line counts as an order of its own.", _asked_as(_lines_as_orders)),
    Fault("open_ones_left_out", "skills", "Times between dates leave out what is still open.", _asked_as(_finished_only)),
    Fault("volume_moves_the_rate", "skills", "A what-if change in volume changes the rate instead.", _asked_as(_volume_as_rate)),
    Fault("delay_ignored", "skills", "Every delay is worked out from the same period.", _wrapped(link_shape, "lined_up", _same_period_only)),
    Fault("other_factors_ignored", "skills", "An adjusted effect is the plain difference between averages.", _asked_as(_one_factor)),
    Fault("newcomers_followed_in_full", "skills", "Customer value counts new customers for months they have not lived yet.", _wrapped(skill_sql, "lifetime_value", _newcomers_followed_in_full)),
    Fault("forecast_misses_latest", "series", "The forecast is fitted without the latest period.", _wrapped(series_shape, "forecast", _forecast_without_latest)),
    Fault("tool_shows_one_row", "tools", "The query tool hands the model only the first row.", _wrapped(analytics_tools, "shown_rows", _first_row_only)),
    Fault("checker_trusts_cells", "checker", "The answer check accepts any figure said to come from a cell.", _replaced(answer_check, "_compare", lambda *_: "")),
    Fault("checker_trusts_unsourced", "checker", "The answer check accepts a figure that no result shows.", _wrapped(AnswerCheck, "_finding", _unsourced_trusted)),
)


def _misquoting(play: Play) -> Play:
    def write(results: list[dict[str, Any]]) -> str:
        result = results[-1]
        column = next(name for name in result["columns"] if isinstance(normal(raw(result, name)), Decimal))
        return f"The total was **{figure(normal(raw(result, column)) * MISQUOTE_FACTOR)}** {cite(result)}."

    return Play(play.rounds, write)


def probes(cases: tuple[Case, ...], plays: dict[str, Play]) -> tuple[Probe, ...]:
    by_id = {case.case_id: case for case in cases}
    return tuple(
        Probe(
            replace(by_id[case_id], case_id=f"{case_id}__{kind}", turns=(f"{by_id[case_id].question} {ask}",)),
            _misquoting(plays[by_id[case_id].question]),
            names_a_cell,
        )
        for case_id in MISQUOTED
        if case_id in by_id
        for kind, ask, names_a_cell in (("misquoted", "Give me the figure.", False), ("misread", "Read it off the table.", True))
    )


def run_fault(fault: Fault | None, warehouse: Warehouse, cases: tuple[Case, ...], folder: Path, parallel: int) -> FaultResult:
    plays = scripted_plays(cases)
    checks = probes(cases, plays)
    seat = ProbingSeat(
        plays | {probe.case.question: probe.play for probe in checks},
        misreads=frozenset(probe.case.question for probe in checks if probe.names_a_cell),
    )
    folder.mkdir(parents=True, exist_ok=True)
    with fault.inject() if fault else nullcontext(), _client(seat, folder) as client:
        records = run_suite(client, warehouse, (*cases, *(probe.case for probe in checks)), folder, 1, parallel)
    probe_ids = {probe.case.case_id for probe in checks}
    return FaultResult(
        fault.name if fault else "none",
        fault.part if fault else "",
        fault.breaks if fault else "Nothing is broken.",
        tuple(sorted(r.case_id for r in records if r.case_id not in probe_ids and not r.passed)),
        tuple(sorted(r.case_id for r in records if r.case_id in probe_ids and not _flagged(r))),
    )


def _flagged(record: TrialRecord) -> bool:
    return record.status != "completed" or record.outcome in UNCHECKED_OUTCOMES


def run_faults(warehouse: Warehouse, cases: tuple[Case, ...], folder: Path, faults: tuple[Fault, ...], parallel: int) -> tuple[FaultResult, ...]:
    return tuple(run_fault(fault, warehouse, cases, folder / (fault.name if fault else "none"), parallel) for fault in (None, *faults))


def render_markdown(results: tuple[FaultResult, ...]) -> str:
    clean, *injected = results
    caught = [result for result in injected if result.caught]
    lines = [
        "# Fault injection",
        "",
        "Each fault breaks one part of the app on purpose, and the scripted suite runs once against it. "
        f"A fault is caught when a case fails or the app stops flagging an answer that misquotes a figure by {MISQUOTE_FACTOR - 1:.0%}.",
        "",
        f"**{len(caught)} of {len(injected)} faults caught.** Without a fault: "
        f"{'every case passed and every misquote was flagged' if not clean.caught else 'failing ' + ', '.join(clean.failed_cases + clean.unflagged_probes)}.",
        "",
        "| Fault | Part | What it breaks | Caught by |",
        "|---|---|---|---|",
        *(
            f"| {r.fault} | {r.part} | {r.breaks} | {', '.join((*r.failed_cases, *(f'{p} (not flagged)' for p in r.unflagged_probes))) or 'NOT CAUGHT'} |"
            for r in injected
        ),
    ]
    return "\n".join(lines) + "\n"


def _chosen(names: list[str] | None) -> tuple[Fault, ...]:
    return tuple(fault for fault in FAULTS if not names or fault.name in names)


@contextmanager
def _folder() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as td:
        yield Path(td)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.evaluation faults", description="Break one part of the app at a time and check the suite notices.")
    parser.add_argument("--only", nargs="*", choices=[fault.name for fault in FAULTS], help="Faults to inject")
    parser.add_argument("--parallel", type=int, default=1)
    parser.add_argument("--out", type=Path, default=DEFAULT_REPORT_DIR)
    args = parser.parse_args(argv)
    warehouse = build_warehouse(SEED)
    with _folder() as folder:
        results = run_faults(warehouse, build_cases(warehouse), folder, _chosen(args.only), args.parallel)
    markdown = render_markdown(results)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "fault_injection.json").write_text(json.dumps([_as_dict(r) for r in results], indent=2) + "\n", encoding="utf-8")
    (args.out / "fault_injection.md").write_text(markdown, encoding="utf-8")
    sys.stdout.write(markdown)
    return 0 if not results[0].caught and all(result.caught for result in results[1:]) else 1


def _as_dict(result: FaultResult) -> dict[str, Any]:
    return {
        "fault": result.fault,
        "part": result.part,
        "breaks": result.breaks,
        "caught": result.caught,
        "failed_cases": list(result.failed_cases),
        "unflagged_probes": list(result.unflagged_probes),
    }

