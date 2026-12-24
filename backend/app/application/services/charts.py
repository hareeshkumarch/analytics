from collections.abc import Collection, Iterable
from typing import Any

from app.application.services.chart_points import ChartShape, Row, as_label, as_number
from app.application.services.skill_charts import SKILL_CHARTS, skill_chart
from app.domain.formats import is_iso_moment, without_control_runs
from app.domain.models import ChartSpec

MAX_CHARTS = 3
MAX_POINTS = 50
MAX_SERIES = 3
MAX_TITLE_CHARS = 120
MIN_CHART_POINTS = 2
CHARTABLE_OPERATIONS = frozenset(
    {
        "aggregate",
        "contribution_breakdown",
        "compare_periods",
        "distribution",
        "reconciliation_lookup",
        "trend",
        "explain_change",
        "forecast",
        "anomalies",
        *SKILL_CHARTS,
    }
)
PERCENT = "percent"

def _is_numeric_column(rows: list[list[Any]], index: int) -> bool:
    values = [r[index] for r in rows if r[index] is not None]
    return bool(values) and all(as_number(v) is not None for v in values)


def _distribution(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    if not {"bucket_min", "bucket_max", "row_count"} <= set(columns):
        return None
    lo, hi, count = columns.index("bucket_min"), columns.index("bucket_max"), columns.index("row_count")
    points: list[Row] = []
    for r in rows:
        low, high = as_number(r[lo]), as_number(r[hi])
        if low is None or high is None:
            continue
        points.append((f"{low:g}–{high:g}", as_number(r[count])))
    return "histogram", "range", ("row_count",), points


def _compare_periods(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    if not {"current_value", "previous_value"} <= set(columns):
        return None
    cur, prev = columns.index("current_value"), columns.index("previous_value")
    groups = [i for i, name in enumerate(columns) if i not in (cur, prev)]
    if not groups:
        if len(rows) != 1:
            return None
        return "bar", "period", ("value",), [
            ("Previous period", as_number(rows[0][prev])),
            ("Current period", as_number(rows[0][cur])),
        ]
    key = groups[0]
    points: list[Row] = [(as_label(r[key]), as_number(r[prev]), as_number(r[cur])) for r in rows]
    return "bar", columns[key], ("previous_value", "current_value"), points


def _reconciliation(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    if not {"match_key", "left_total", "right_total"} <= set(columns):
        return None
    key, left, right = columns.index("match_key"), columns.index("left_total"), columns.index("right_total")
    points: list[Row] = [(as_label(r[key]), as_number(r[left]), as_number(r[right])) for r in rows]
    return "bar", "match_key", ("left_total", "right_total"), points


def _drivers(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    if not {"dimension", "segment", "shift_effect", "rate_effect", "finding"} <= set(columns):
        return None
    at = {name: columns.index(name) for name in ("dimension", "segment", "shift_effect", "rate_effect", "finding")}
    found = [r for r in rows if r[at["finding"]] == "driver"]
    points: list[Row] = [(f"{r[at['dimension']]}: {as_label(r[at['segment']])}", as_number(r[at["shift_effect"]]), as_number(r[at["rate_effect"]])) for r in found]
    return "bar", "segment", ("shift_effect", "rate_effect"), points


def _trend(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    if "period" not in columns or "moving_average" not in columns or len(columns) < 3:
        return None
    period, average = columns.index("period"), columns.index("moving_average")
    value = next(i for i in range(len(columns)) if i not in (period, average))
    if "year_ago" in columns:
        return _line(columns, rows, ("year_ago",))
    points: list[Row] = [(as_label(r[period]), as_number(r[value]), as_number(r[average])) for r in rows]
    points.sort(key=lambda p: str(p[0]))
    return "line", "period", (columns[value], "moving_average"), points


def _line(columns: list[str], rows: list[list[Any]], extra: tuple[str, ...]) -> ChartShape | None:
    if len(columns) < 2 or any(name not in columns for name in extra):
        return None
    picked = [1, *(columns.index(name) for name in extra)]
    points: list[Row] = [(as_label(r[0]), *(as_number(r[i]) for i in picked)) for r in rows]
    return "line", columns[0], tuple(columns[i] for i in picked), points


def _grouped(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    if len(rows) < MIN_CHART_POINTS or len(columns) < MIN_CHART_POINTS:
        return None
    numeric = [i for i in range(len(columns)) if _is_numeric_column(rows, i)]
    labels = [i for i in range(len(columns)) if i not in numeric]
    x = labels[0] if labels else 0
    series = [i for i in numeric if i != x][:MAX_SERIES]
    if not series or len(labels) > 1:
        return None
    points: list[Row] = [(as_label(r[x]), *(as_number(r[i]) for i in series)) for r in rows]
    is_dates = all(isinstance(p[0], str) and is_iso_moment(p[0]) for p in points)
    if is_dates:
        points.sort(key=lambda p: str(p[0]))
    return ("line" if is_dates else "bar"), columns[x], tuple(columns[i] for i in series), points


def _chart_for(evidence: dict[str, Any]) -> ChartSpec | None:
    operation = evidence.get("operation")
    columns = [str(c) for c in evidence.get("columns") or []]
    rows = [list(r) for r in evidence.get("rows") or [] if isinstance(r, (list, tuple)) and len(r) == len(columns)]
    if operation not in CHARTABLE_OPERATIONS or not rows:
        return None
    if operation in SKILL_CHARTS:
        shape = skill_chart(str(operation), evidence.get("query_ir") or {}, columns, rows)
    elif operation == "distribution":
        shape = _distribution(columns, rows)
    elif operation == "compare_periods":
        shape = _compare_periods(columns, rows)
    elif operation == "reconciliation_lookup":
        shape = _reconciliation(columns, rows)
    elif operation == "trend":
        shape = _trend(columns, rows)
    elif operation == "explain_change":
        shape = _drivers(columns, rows)
    elif operation == "forecast":
        shape = _line(columns, rows, ("forecast", "lower", "upper"))
    elif operation == "anomalies":
        shape = _line(columns, rows, ("expected",))
    else:
        shape = _grouped(columns, rows)
    if shape is None:
        return None
    chart_type, x_field, y_fields, points = shape
    currencies = evidence.get("currencies") or {}
    percent = set(evidence.get("percent_columns") or ())
    units = [PERCENT if y in percent else currencies.get(y, currencies.get("current_value")) for y in y_fields]
    kept = [i for i, unit in enumerate(units) if unit == units[0]]
    y_fields = tuple(y_fields[i] for i in kept)
    points = [(p[0], *(p[1 + i] for i in kept)) for p in points]
    points = [p for p in points if any(v is not None for v in p[1:])]
    if len(points) < MIN_CHART_POINTS:
        return None
    cut = len(points) > MAX_POINTS
    points = points[-MAX_POINTS:] if chart_type == "line" else points[:MAX_POINTS]
    evidence_id = str(evidence["evidence_id"])
    purpose = without_control_runs(str(evidence.get("purpose") or "")).strip()
    title = (purpose or f"{', '.join(y_fields)} by {x_field}")[:MAX_TITLE_CHARS]
    row_count = evidence.get("row_count")
    return ChartSpec(
        chart_id=f"chart_{evidence_id.removeprefix('ev_')}",
        chart_type=chart_type,
        title=title,
        x_field=x_field,
        y_fields=y_fields,
        evidence_id=evidence_id,
        rows=tuple(points),
        truncated=bool(
            cut or evidence.get("truncated") or (isinstance(row_count, int) and row_count > len(rows))
        ),
        currency=None if units[0] == PERCENT else units[0],
        percent=units[0] == PERCENT,
    )


def build_answer_charts(evidence: Iterable[dict[str, Any]], cited_ids: Collection[str]) -> tuple[ChartSpec, ...]:
    charts: list[ChartSpec] = []
    seen: set[str] = set()
    for item in evidence:
        evidence_id = item.get("evidence_id")
        if not evidence_id or evidence_id in seen or evidence_id not in cited_ids:
            continue
        seen.add(evidence_id)
        chart = _chart_for(item)
        if chart is not None:
            charts.append(chart)
        if len(charts) == MAX_CHARTS:
            break
    return tuple(charts)


def chart_from_dict(data: dict[str, Any]) -> ChartSpec:
    return ChartSpec(
        chart_id=str(data["chart_id"]),
        chart_type=str(data["chart_type"]),
        title=str(data.get("title") or ""),
        x_field=str(data.get("x_field") or ""),
        y_fields=tuple(str(y) for y in data.get("y_fields") or ()),
        evidence_id=str(data.get("evidence_id") or ""),
        rows=tuple(tuple(r) for r in data.get("rows") or ()),
        truncated=bool(data.get("truncated")),
        currency=str(data["currency"]) if data.get("currency") else None,
        percent=bool(data.get("percent")),
    )
