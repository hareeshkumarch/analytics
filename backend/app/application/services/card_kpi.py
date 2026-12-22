import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from app.application.services.analytics_tools import cell_number, matched_metric_ids
from app.application.services.card_spec import CHANGE_COLUMNS, group_columns, table_kinds
from app.application.services.semantic_metrics import ROW_COUNT_FIELD, definition_filters, definition_polarity, metric_polarity
from app.application.services.verification import restate_figure
from app.domain.cards import CardCompare, CardFigure, CellRef
from app.domain.column_types import ColumnKind
from app.domain.periods import (
    RelativePeriod,
    describe_range,
    describe_unit,
    range_step,
    shift_range,
    shift_units,
    unit_start,
    year_earlier,
)
from app.domain.polarity import Polarity
from app.domain.query_dates import query_date_ranges
from app.domain.query_ir import (
    MAX_QUERY_ROWS,
    AggregateFunction,
    AggregateMetricSpec,
    AggregateQueryIR,
    ComparePeriodsQueryIR,
    ContributionBreakdownQueryIR,
    FilterOperator,
    FilterPredicate,
    QueryIR,
    TrendQueryIR,
)

if TYPE_CHECKING:
    from app.application.services.card_executor import CardExecution, Source

logger = logging.getLogger(__name__)

TREND_POINTS = 12
MIN_TREND_POINTS = 3
MAX_POINTS_PER_PERIOD = 31
MAX_PERCENT = 1000
DAYS_LOOKED_AT = 400
UNLIKELY = 0.01
SUMMED = (AggregateFunction.SUM, AggregateFunction.COUNT)
COUNTS_FROM_ZERO = (*SUMMED, AggregateFunction.COUNT_DISTINCT)
CHANGES = ("difference", "percent_change")
CURRENCY_SIGNS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥"}
GRAINS = ("day", "week", "month", "quarter", "year")

Span = tuple[date, date]


def _days(span: Span) -> int:
    return (span[1] - span[0]).days + 1


@dataclass(frozen=True, slots=True)
class Measure:
    table_id: str
    metric: AggregateMetricSpec
    date_field: str
    filters: tuple[FilterPredicate, ...]
    start: date
    end: date | None
    step: tuple[str, int] | None

    def over(self, span: Span) -> "Measure":
        return replace(self, start=span[0], end=span[1])

    def is_same(self, other: "Measure") -> bool:
        return self.start == other.start and self.end == other.end and self._subject() == other._subject()

    def follows(self, other: "Measure") -> bool:
        return self._subject() == other._subject() and other.start < self.start

    def _subject(self) -> tuple[Any, ...]:
        return self.table_id, self.metric.func, self.metric.field_id, self.date_field, frozenset(self.filters)

    def within(self, span: Span) -> tuple[FilterPredicate, ...]:
        start, end = span
        return (
            *self.filters,
            FilterPredicate(self.date_field, FilterOperator.GTE, start.isoformat()),
            FilterPredicate(self.date_field, FilterOperator.LT, (end + timedelta(days=1)).isoformat()),
        )


@dataclass(frozen=True, slots=True)
class Reach:
    """The days a table's rows cover. `first` is None when they go back further than was read; `whole` when `last` is over."""

    first: date | None
    last: date
    whole: bool

    def covers_start(self, span: Span) -> bool:
        return self.first is None or (self.first - span[0]).days * 10 <= _days(span)


def data_has_ended(active: Sequence[bool], silent_days: int) -> bool:
    """Quiet days mean missing data only when that many in a row are unlikely at the table's usual rate."""
    quiet = 1 - sum(active) / (len(active) + 1)
    return silent_days > 0 and quiet**silent_days < UNLIKELY


@dataclass(frozen=True, slots=True)
class CurrentPeriod:
    start: date
    end: date
    step: tuple[str, int]
    finished: bool
    so_far: bool

    def period_before(self) -> Span:
        unit, count = self.step
        return shift_range(self.start, self.end, unit, count, finished=self.finished)

    def year_before(self) -> Span:
        return year_earlier(self.start, self.end, self.step[0], finished=self.finished)


@dataclass(frozen=True, slots=True)
class TrendPlan:
    grain: str
    periods: tuple[date, ...]

    def span(self, period: date) -> Span:
        return period, shift_units(period, self.grain, 1) - timedelta(days=1)


def _group_filters(labels: Mapping[str, Any], kinds: Mapping[str, ColumnKind]) -> tuple[FilterPredicate, ...] | None:
    if any(kinds.get(column) == "date" for column in labels):
        return None
    return tuple(
        FilterPredicate(column, FilterOperator.IS_NULL) if value is None else FilterPredicate(column, FilterOperator.EQ, value)
        for column, value in labels.items()
    )


def read_measure(
    ir: QueryIR, column: str, labels: Mapping[str, Any], kinds: Mapping[str, ColumnKind], periods: Mapping[str, RelativePeriod]
) -> Measure | None:
    """What a figure of a query's result measures, or None when it isn't one metric over one period."""
    group = _group_filters(labels, kinds)
    ranges, understood = query_date_ranges(ir, kinds)
    if group is None or not understood:
        return None
    if isinstance(ir, ComparePeriodsQueryIR):
        target = {"current_value": "current", "previous_value": "previous"}.get(column)
        span = next((r for r in ranges if r.target == target), None)
        if span is None or span.start is None:
            return None
        others = tuple(f for f in ir.filters if f.field_id != ir.date_field)
        step = periods["current"].step if "current" in periods else None
        return Measure(ir.table_id, ir.metric, ir.date_field, (*others, *group), span.start, span.end, step)
    if not isinstance(ir, (AggregateQueryIR, ContributionBreakdownQueryIR)):
        return None
    metrics = ir.metrics if isinstance(ir, AggregateQueryIR) else (ir.metric,)
    metric = next((m for m in metrics if m.alias == column), None)
    if metric is None or len(ranges) != 1 or ranges[0].start is None or ranges[0].lower is None:
        return None
    start, end, lower, upper = ranges[0].start, ranges[0].end, ranges[0].lower, ranges[0].upper
    others = tuple(f for i, f in enumerate(ir.filters) if i not in (lower, upper))
    step = periods["filters"].step if "filters" in periods else None
    return Measure(ir.table_id, metric, ir.filters[lower].field_id, (*others, *group), start, end, step)


def read_trend_measure(ir: TrendQueryIR, periods: Sequence[date]) -> Measure:
    others = tuple(f for f in ir.filters if f.field_id != ir.date_field)
    end = shift_units(periods[-1], ir.grain, 1) - timedelta(days=1)
    return Measure(ir.table_id, ir.metric, ir.date_field, others, periods[0], end, (ir.grain, len(periods)))


def current_period(measure: Measure, reach: Reach) -> CurrentPeriod | None:
    if measure.start > reach.last:
        return None
    end = min(measure.end or reach.last, reach.last)
    unit, count = measure.step or range_step(measure.start, measure.end or end)
    on_calendar = unit != "day" and unit_start(measure.start, unit) == measure.start
    last_day = shift_units(measure.start, unit, count) - timedelta(days=1)
    covered = (reach.last, reach.whole)
    return CurrentPeriod(
        measure.start,
        end,
        (unit, count),
        finished=measure.end is not None and (measure.end, True) <= covered,
        so_far=on_calendar and covered < (last_day, True),
    )


def fair_span(current: CurrentPeriod, asked: Span) -> Span:
    """The dates an answer compared with, cut short where they would set a whole period against an unfinished one."""
    alike = (current.period_before(), current.year_before())
    return next((span for span in alike if span[0] == asked[0] and span[1] < asked[1]), asked)


def plan_trend(current: CurrentPeriod) -> TrendPlan:
    """Twelve periods or more, so that the line reaches back over the period before."""
    unit = current.step[0]
    for grain in GRAINS[GRAINS.index("month" if unit == "year" else unit) :]:
        first, periods = unit_start(current.start, grain), [unit_start(current.end, grain)]
        while len(periods) <= MAX_POINTS_PER_PERIOD and periods[-1] > first:
            periods.append(shift_units(periods[-1], grain, -1))
        if len(periods) <= MAX_POINTS_PER_PERIOD:
            break
    earliest = unit_start(current.period_before()[0], grain)
    while len(periods) < TREND_POINTS or periods[-1] > earliest:
        periods.append(shift_units(periods[-1], grain, -1))
    return TrendPlan(grain, tuple(reversed(periods)))


def describe_change(now: Decimal, before: Decimal, style: str, polarity: Polarity) -> dict[str, Any]:
    difference, rate = now - before, style.endswith("%")
    text = f"{abs(difference):.1f} pts" if rate else restate_figure(style, abs(difference))
    share = abs(difference / before * 100) if before > 0 and not rate else None
    if share is not None and share < MAX_PERCENT:
        text = f"{share:.1f}".removesuffix(".0") + "%"
    direction = "up" if difference > 0 else "down"
    if not re.search(r"[1-9]", text):
        direction, text = "flat", ""
    elif not before and not rate:
        direction, text = "new", ""
    wanted = {"higher_is_better": "up", "lower_is_better": "down"}.get(polarity)
    judged = wanted is not None and direction in ("up", "down")
    return {
        "direction": direction,
        "text": text,
        "difference": f"{difference:+.1f} pts" if rate else restate_figure(style, difference, signed=True),
        "tone": "neutral" if not judged else "good" if direction == wanted else "bad",
    }


def compared_in_words(kpi: dict[str, Any]) -> str:
    previous, change = kpi["previous"], kpi["change"]
    if previous is None or change is None:
        return str(kpi["note"] or "")
    moved = {"up": f"Up {change['text']} from", "down": f"Down {change['text']} from", "flat": "About the same as", "new": "New, up from"}
    now = f"{kpi['period']} so far" if kpi["so_far"] else kpi["period"]
    return f"{moved[change['direction']]} {previous['text']}, {now} compared with {previous['period']}."


@dataclass(frozen=True, slots=True)
class _Subject:
    measure: Measure
    now: CellRef
    earlier: CellRef | None = None
    asked: Span | None = None
    is_change: bool = False


@dataclass(frozen=True, slots=True)
class _Style:
    pattern: str
    factor: int = 1

    def text(self, value: Decimal) -> str:
        return restate_figure(self.pattern, value * self.factor)


def _row(source: str, column: str, index: int = 0) -> CellRef:
    return {"source": source, "column": column, "row": {"by": "index", "index": index}}


class HeadlineKpi:
    def __init__(self, run: "CardExecution") -> None:
        self.run = run
        self.data_ends: date | None = None
        self.told: list[list[Measure]] = []

    def build(self) -> dict[str, Any] | None:
        subject = self._subject()
        reach = self._reach(subject.measure) if subject else None
        current = current_period(subject.measure, reach) if subject and reach else None
        if subject is None or reach is None or current is None:
            return None
        measure, label, style = subject.measure, self._label(subject.now), self._style(subject.now)
        compare = self._compare(subject)
        now, evidence_id = self.run.cell(subject.now)
        kpi: dict[str, Any] = {
            "label": label,
            "text": None if now is None else style.text(now),
            "start": current.start.isoformat(),
            "end": current.end.isoformat(),
            "period": describe_range(current.start, current.end),
            "so_far": current.so_far,
            "evidence_id": evidence_id,
            "is_change": subject.is_change,
            "polarity": self._polarity(measure, label),
            "compare": compare["mode"],
            "answer_compared": subject.earlier is not None,
            "previous": None,
            "change": None,
            "note": None,
        }
        span = self._span(subject, current, compare)
        if span is not None and now is not None:
            kpi.update(self._comparison(kpi, subject, current, reach, span, now, style))
        return {**kpi, "summary": compared_in_words(kpi), "trend": self._trend(measure, current, reach, style, label)}

    def _comparison(
        self, kpi: dict[str, Any], subject: _Subject, current: CurrentPeriod, reach: Reach, span: Span, now: Decimal, style: _Style
    ) -> dict[str, Any]:
        measure, then = subject.measure, describe_range(*span)
        if reach.first and not subject.is_change and not reach.covers_start(span):
            return {"note": f"The data starts on {describe_range(reach.first, reach.first)}, too late to compare with {then}."}
        if span[1] > reach.last:
            return {"note": f"The data ends on {describe_range(reach.last, reach.last)}, before the end of {then}."}
        before, evidence_id = self._earlier_total(subject, span, f"{kpi['label']}, {then}")
        if before is None:
            return {"note": f"There is nothing in {then} to compare with."}
        note = None
        lengths = sorted((_days((current.start, current.end)), _days(span)))
        alike = span in (current.period_before(), current.year_before())
        if measure.metric.func in COUNTS_FROM_ZERO and not alike and lengths[1] * 20 > lengths[0] * 23:
            note = f"This compares {_days((current.start, current.end))} days with {_days(span)}."
        change = describe_change(now * style.factor, before * style.factor, style.pattern, kpi["polarity"])
        self.told = [[measure, measure.over(span)], [measure.over(span)]]
        if subject.is_change:
            self.told.append([measure])
        elif subject.asked and kpi["compare"] == "answer":
            self.told.append([measure, measure.over(subject.asked)])
        return {
            "previous": {
                "text": style.text(before),
                "start": span[0].isoformat(),
                "end": span[1].isoformat(),
                "period": then,
                "evidence_id": evidence_id,
            },
            "change": {**change, "tone": "neutral"} if note else change,
            "note": note,
        }

    def tells(self, figure: CardFigure) -> bool:
        """Whether the comparison already shows this figure, or a fairer form of it."""
        ref: CellRef = {"source": figure["source"], "column": figure["column"], "row": figure["row"]}
        derived = self.run.derived.get(ref["source"])
        pair = derived["inputs"] if derived and derived["operation"] in CHANGES else self._cells_of_a_growth(ref)
        cells = pair or [ref]
        shown = [measure for cell in cells if (measure := self._measure(cell))]
        return len(shown) == len(cells) and any(
            len(told) == len(shown) and all(a.is_same(b) for a, b in zip(told, shown)) for told in self.told
        )

    def _subject(self) -> _Subject | None:
        headline = self.run.spec["headline"]
        if headline is None:
            return None
        ref: CellRef = {"source": headline["source"], "column": headline["column"], "row": headline["row"]}
        derived = self.run.derived.get(ref["source"])
        if derived is None:
            pair = self._cells_of_a_growth(ref)
        elif derived["operation"] in CHANGES:
            pair = derived["inputs"]
        else:
            total = self._measure(derived["inputs"][0]) if derived["operation"] == "sum" and len(derived["inputs"]) == 1 else None
            return _Subject(total, ref) if total else None
        if pair:
            measure, before = (self._measure(cell) for cell in pair)
            if measure is None or before is None or before.end is None or not measure.follows(before):
                return None
            return _Subject(measure, pair[0], pair[1], (before.start, before.end), is_change=True)
        measure = self._measure(ref)
        if measure is None:
            return None
        beside = self._cell_beside(ref)
        before = self._measure(beside) if beside else None
        return _Subject(measure, ref, beside, (before.start, before.end)) if before and before.end else _Subject(measure, ref)

    def _measure(self, ref: CellRef) -> Measure | None:
        source, column, pick = self.run.sources.get(ref["source"]), ref["column"], ref["row"]
        if source is None or source.ir is None or source.query is None or column is None or pick["by"] in ("max", "min"):
            return None
        ir, rows = source.ir, self.run.pick_rows(source, column, pick)
        if not rows:
            return None
        if isinstance(ir, TrendQueryIR):
            if column != ir.metric.alias or (len(rows) > 1 and ir.metric.func not in SUMMED):
                return None
            return read_trend_measure(ir, [date.fromisoformat(str(source.rows[row][source.at("period")])[:10]) for row in rows])
        labels: dict[str, Any] = {}
        if len(rows) == 1:
            labels = {g: source.rows[rows[0]][source.at(g)] for g in group_columns(ir) if g in source.evidence["columns"]}
        elif pick["by"] != "all" or source.evidence["row_count"] >= getattr(ir, "limit", 0):
            return None
        periods = {slot["target"]: RelativePeriod.from_dict(slot["period"]) for slot in source.query["dates"]}
        measure = read_measure(ir, column, labels, table_kinds(ir, self.run.kinds), periods)
        return measure if len(rows) == 1 or (measure and measure.metric.func in SUMMED) else None

    def _cells_of_a_growth(self, ref: CellRef) -> list[CellRef]:
        source = self.run.sources.get(ref["source"])
        if source is None or not isinstance(source.ir, TrendQueryIR) or ref["column"] not in CHANGE_COLUMNS:
            return []
        rows = self.run.pick_rows(source, ref["column"], ref["row"])
        if ref["row"]["by"] in ("max", "min") or not rows or not rows[0]:
            return []
        return [_row(ref["source"], source.ir.metric.alias, index) for index in (rows[0], rows[0] - 1)]

    def _cell_beside(self, ref: CellRef) -> CellRef | None:
        source = self.run.sources[ref["source"]]
        if not isinstance(source.ir, ComparePeriodsQueryIR) or ref["column"] != "current_value":
            return None
        return _row(ref["source"], "previous_value", self.run.pick_rows(source, ref["column"], ref["row"])[0])

    def _label(self, ref: CellRef) -> str:
        source = self.run.sources[ref["source"]]
        rows = self.run.pick_rows(source, ref["column"], ref["row"])
        one_group = source.ir is not None and not isinstance(source.ir, TrendQueryIR) and len(rows) == 1
        return ", ".join(part for part in (self.run.label_of(ref), self.run.row_label(source, rows[0]) if one_group else "") if part)

    def _style(self, ref: CellRef) -> _Style:
        spec = self.run.spec
        stated = next((f for f in (spec["headline"], *spec["figures"]) if f and (f["source"], f["column"]) == (ref["source"], ref["column"])), None)
        if stated is not None:
            return _Style(stated["style"], stated["factor"])
        value, _ = self.run.cell(ref)
        currency = self.run.sources[ref["source"]].evidence["currencies"].get(str(ref["column"]), "")
        whole = value is None or abs(value) >= 100 or value == value.to_integral_value()
        return _Style(CURRENCY_SIGNS.get(currency, f"{currency} " if currency else "") + ("1,234" if whole else "1.23"))

    def _compare(self, subject: _Subject) -> CardCompare:
        chosen = self.run.spec.get("compare")
        if subject.is_change or (subject.earlier and chosen is None):
            return {"mode": "answer"}
        if chosen is None or (chosen["mode"] == "answer" and subject.earlier is None):
            return {"mode": "previous_period"}
        return chosen

    @staticmethod
    def _span(subject: _Subject, current: CurrentPeriod, compare: CardCompare) -> Span | None:
        mode = compare["mode"]
        if mode == "answer" and subject.asked:
            return subject.asked if subject.is_change else fair_span(current, subject.asked)
        if mode == "baseline":
            return date.fromisoformat(compare["start"]), date.fromisoformat(compare["end"])
        return {"previous_period": current.period_before(), "previous_year": current.year_before()}.get(mode)

    def _try(self, key: str, ir: QueryIR, max_rows: int = 1) -> "Source | None":
        """An extra query. The card stands without it, so a failure only leaves out what it was for."""
        try:
            return self.run.query(key, ir, ir, max_rows=max_rows)
        except Exception:  # noqa: BLE001
            logger.exception("Could not run %s of the card of run %s", key, self.run.spec["run_id"])
            return None

    def _reach(self, measure: Measure) -> Reach | None:
        """How far the data goes. Rows dated after today count when the card asked for those days."""
        limit = min(self.run.today, self.run.imported_on() or self.run.today)
        rows, table = AggregateMetricSpec("rows", AggregateFunction.COUNT, ROW_COUNT_FIELD), measure.table_id
        until = (FilterPredicate(measure.date_field, FilterOperator.LT, (limit + timedelta(days=1)).isoformat()),)
        daily = TrendQueryIR(
            table_id=table, date_field=measure.date_field, metric=rows, grain="day", filters=until, limit=MAX_QUERY_ROWS
        )
        found = self._try("kpi_days", daily, max_rows=MAX_QUERY_ROWS)
        if found is None or not found.rows:
            return None
        days = [date.fromisoformat(str(row[found.at("period")])[:10]) for row in found.rows]
        first, last = None if found.evidence["truncated"] else days[0], days[-1]
        if measure.end and measure.end > limit:
            later = measure.within((limit + timedelta(days=1), measure.end))
            ahead = self._try("kpi_ahead", AggregateQueryIR(table_id=table, metrics=(rows,), filters=later, limit=1))
            if ahead is not None and ahead.rows[0][0]:
                return Reach(first, measure.end, True)
        active = [bool(row[found.at("rows")]) for row in found.rows[-DAYS_LOOKED_AT:]]
        if data_has_ended(active, (limit - last).days):
            self.data_ends = last
            return Reach(first, last, True)
        return Reach(first, limit, False)

    def _earlier_total(self, subject: _Subject, span: Span, purpose: str) -> tuple[Decimal | None, str | None]:
        measure = subject.measure
        if subject.earlier and span == subject.asked:
            value, evidence_id = self.run.cell(subject.earlier)
        else:
            total = AggregateQueryIR(
                table_id=measure.table_id, metrics=(measure.metric,), filters=measure.within(span), limit=1, purpose=purpose
            )
            source = self._try("kpi_previous", total)
            if source is None:
                return None, None
            self.run.sources["kpi_previous"] = source
            value, evidence_id = self.run.cell(_row("kpi_previous", measure.metric.alias))
        return Decimal(0) if value is None and measure.metric.func in COUNTS_FROM_ZERO else value, evidence_id

    def _trend(self, measure: Measure, current: CurrentPeriod, reach: Reach, style: _Style, label: str) -> dict[str, Any] | None:
        plan = plan_trend(current)
        periods = [period for period in plan.periods if reach.covers_start(plan.span(period))]
        if len(periods) < MIN_TREND_POINTS:
            return None
        span = (periods[0], current.end)
        trend = TrendQueryIR(
            table_id=measure.table_id,
            date_field=measure.date_field,
            metric=measure.metric,
            grain=plan.grain,
            filters=measure.within(span),
            limit=len(periods),
            purpose=f"{label} by {plan.grain}, {describe_range(*span)}",
        )
        source = self._try("kpi_trend", trend, max_rows=len(periods))
        if source is None:
            return None
        empty = Decimal(0) if measure.metric.func in COUNTS_FROM_ZERO else None
        values = {str(row[source.at("period")])[:10]: cell_number(row[source.at(measure.metric.alias)]) for row in source.rows}
        points = []
        for period in periods:
            value, last_day = values.get(period.isoformat()), plan.span(period)[1]
            shown = empty if value is None else value
            points.append(
                {
                    "start": period.isoformat(),
                    "label": describe_unit(period, plan.grain),
                    "value": None if shown is None else float(shown * style.factor),
                    "text": None if shown is None else style.text(shown),
                    "current": last_day >= current.start,
                    "partial": last_day > current.end or (last_day == reach.last and not reach.whole),
                }
            )
        if sum(point["value"] is not None for point in points) < MIN_TREND_POINTS:
            return None
        self.run.sources["kpi_trend"] = source
        return {"grain": plan.grain, "points": points, "evidence_id": source.evidence["evidence_id"]}

    def _polarity(self, measure: Measure, label: str) -> Polarity:
        semantics = self.run.semantics
        measured = AggregateQueryIR(table_id=measure.table_id, metrics=(measure.metric,), filters=measure.filters)
        used = matched_metric_ids(measured, semantics)
        definition = next((d for d in semantics.get("metrics") or [] if d.get("metric_id") in used), None)
        if definition is None:
            return metric_polarity(f"{label} {measure.metric.alias}", measure.table_id, measure.filters)
        extra = tuple(f for f in measure.filters if f not in definition_filters(definition))
        return metric_polarity("", "", extra, definition_polarity(definition))
