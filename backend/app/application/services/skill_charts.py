from collections.abc import Callable
from typing import Any

from app.application.services.chart_points import ChartShape, Row, as_label, as_number

Draw = Callable[[list[str], list[list[Any]]], ChartShape | None]
BASELINE_COLUMNS = ("group_value", "baseline_group", "value", "baseline_value")


def _series(chart_type: str, columns: list[str], rows: list[list[Any]], label: Callable[[dict[str, Any]], str], x_field: str, names: tuple[str, ...]) -> ChartShape | None:
    if any(name not in columns for name in names):
        return None
    records = [dict(zip(columns, row, strict=True)) for row in rows]
    points: list[Row] = [(label(record), *(as_number(record[name]) for name in names)) for record in records]
    return chart_type, x_field, names, points


def _compare_groups(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    if not set(BASELINE_COLUMNS) <= set(columns):
        return None
    records = [dict(zip(columns, row, strict=True)) for row in rows]
    points: list[Row] = [(as_label(records[0]["baseline_group"]), as_number(records[0]["baseline_value"]))]
    points += [(as_label(record["group_value"]), as_number(record["value"])) for record in records]
    return "bar", "group", ("value",), points


def _correlation(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    return _series("bar", columns, rows, lambda r: f"{r['measure']} and {r['other_measure']}", "pair", ("correlation",))


def _concentration(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    return _series("bar", columns, rows, lambda r: f"Top {(as_number(r['top_share']) or 0) * 100:g}%", "largest", ("share_of_total",))


def _rfm_segments(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    return _series("bar", columns, rows, lambda r: as_label(r["segment"]), "segment", ("share_of_entities", "share_of_total"))


def _bought_together(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    return _series("bar", columns, rows, lambda r: f"{as_label(r['item'])} + {as_label(r['other_item'])}", "pair", ("lift",))


def _time_between(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    group = columns[0]
    return None if group == "p25" else _series("bar", columns, rows, lambda r: as_label(r[group]), group, ("median",))


def _new_vs_returning(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    return _series("line", columns, rows, lambda r: as_label(r["period"]), "period", ("new", "returning", "lost"))


def _scenario_label(columns: list[str]) -> tuple[str, Callable[[dict[str, Any]], str]]:
    if columns[:2] == ["column", "part"]:
        return "part", lambda r: as_label(r["part"]) if r["column"] == r["part"] else f"{as_label(r['column'])}: {as_label(r['part'])}"
    return columns[0], lambda r: as_label(r[columns[0]])


def _what_if(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    part, label = _scenario_label(columns)
    return _series("bar", columns, rows, label, part, ("baseline", "scenario"))


def _what_if_rate(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    part, label = _scenario_label(columns)
    return _series("bar", columns, rows, label, part, ("baseline_rate", "scenario_rate"))


def _adjusted_effects(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    return _series("bar", columns, rows, lambda r: f"{as_label(r['factor'])}: {as_label(r['level'])} against {as_label(r['reference'])}", "factor", ("adjusted_difference", "plain_difference"))


def _delays(grain: str) -> Draw:
    def label(record: dict[str, Any]) -> str:
        late = record["periods_later"]
        return f"{late} {grain}{'' if late == 1 else 's'} later" if late else f"same {grain}"

    return lambda columns, rows: _series("bar", columns, rows, label, "delay", ("correlation",))


def _lifetime_value(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    group, at = columns[0], columns.index("periods_followed")
    if not at:
        return _series("line", columns, rows, lambda r: str(r["periods_followed"]), "periods_followed", ("value_so_far",))
    reached: dict[Any, int] = {}
    for row in rows:
        reached[row[0]] = max(reached.get(row[0], 0), int(row[at]))
    shared = min(reached.values())
    return _series("bar", columns, [row for row in rows if row[at] == shared], lambda r: as_label(r[group]), f"{group}, first {shared} periods", ("value_so_far",))


def _season_pattern(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    return _series("bar", columns, rows, lambda r: str(r["part"]), "part", ("effect",))


def _funnel(columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    return _series("bar", columns, rows, lambda r: as_label(r["step"]), "step", ("entities",))


SKILL_CHARTS: dict[str, Draw] = {
    "compare_groups": _compare_groups,
    "correlation": _correlation,
    "concentration": _concentration,
    "rfm_segments": _rfm_segments,
    "bought_together": _bought_together,
    "time_between": _time_between,
    "new_vs_returning": _new_vs_returning,
    "what_if": _what_if,
    "adjusted_effects": _adjusted_effects,
    "lifetime_value": _lifetime_value,
    "season_pattern": _season_pattern,
    "funnel": _funnel,
}


def skill_chart(operation: str, query: dict[str, Any], columns: list[str], rows: list[list[Any]]) -> ChartShape | None:
    draw = SKILL_CHARTS[operation]
    if operation == "what_if" and query.get("per"):
        draw = _what_if_rate
    elif operation == "correlation" and query.get("max_delay"):
        draw = _delays(query["grain"])
    return draw(columns, rows)
