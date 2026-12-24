import math
import random
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from itertools import product
from typing import Any

from app.domain.query_ir import parse_query_ir
from app.domain.errors import QueryValidationError
from tests.live_support import LiveCase
from tests.support import publish_tables

VARIED = """
CREATE TYPE mood AS ENUM ('calm', 'Busy', 'angry');
CREATE TABLE varied (
    id bigint PRIMARY KEY, label text, padded char(6), feeling mood, tag uuid, doc jsonb, parts int[], secret bytea,
    small smallint, whole bigint, exact numeric(12, 2), open_number numeric, ratio double precision, narrow real, price money,
    is_open boolean, day date, local_at timestamp, zoned_at timestamptz, "Odd ""Name"" here" text
);
"""
LABELS = ["north", "North", "south", "", " south", "Zoë", 'say "hi", ok', "two\nlines", "a,b", "NULL", "\\N", "2026-01-05", "10", None]
FUNCS = ("sum", "count", "avg", "min", "max", "count_distinct")
NUMBERS = ("small", "whole", "exact", "open_number", "ratio", "narrow", "price")
DATES = ("day", "local_at", "zoned_at")
ZONES = ("UTC", "Asia/Kolkata", "America/New_York")
FILTERS: tuple[list[dict[str, Any]], ...] = (
    [],
    [{"field_id": "label", "op": "eq", "value": "north"}],
    [{"field_id": "label", "op": "neq", "value": "north"}],
    [{"field_id": "label", "op": "in", "value": ["North", "", "2026-01-05"]}],
    [{"field_id": "label", "op": "eq", "value": "2026-01-05"}],
    [{"field_id": "label", "op": "gt", "value": "n"}],
    [{"field_id": "padded", "op": "eq", "value": "ab"}],
    [{"field_id": "feeling", "op": "eq", "value": "Busy"}],
    [{"field_id": "label", "op": "is_null"}],
    [{"field_id": "exact", "op": "gt", "value": 12.345}],
    [{"field_id": "open_number", "op": "lte", "value": 0.1}],
    [{"field_id": "ratio", "op": "gt", "value": 0.5}],
    [{"field_id": "narrow", "op": "eq", "value": 0.1}],
    [{"field_id": "ratio", "op": "is_null"}],
    [{"field_id": "small", "op": "in", "value": [1, 2, 3]}],
    [{"field_id": "is_open", "op": "eq", "value": True}],
    [{"field_id": "day", "op": "gte", "value": "2026-02-01"}, {"field_id": "day", "op": "lte", "value": "2026-03-31"}],
    [{"field_id": "zoned_at", "op": "eq", "value": "2026-03-08"}],
    [{"field_id": "zoned_at", "op": "neq", "value": "2026-03-08"}],
    [{"field_id": "local_at", "op": "lt", "value": "2026-02-10T12:30:00"}],
    [{"field_id": "zoned_at", "op": "gte", "value": "2026-03-08T01:30:00"}, {"field_id": "zoned_at", "op": "lt", "value": "2026-04-01"}],
    [{"field_id": "day", "op": "is_null"}],
)


def varied_rows(count: int) -> list[tuple[Any, ...]]:
    pick = random.Random(7)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def maybe(value: Any) -> Any:
        return None if pick.random() < 0.08 else value

    rows = []
    for number in range(count):
        moment = start + timedelta(minutes=pick.randrange(60 * 24 * 100))
        rows.append(
            (
                number,
                pick.choice(LABELS),
                maybe(pick.choice(["ab", "AB", "abc", ""])),
                maybe(pick.choice(["calm", "Busy", "angry"])),
                maybe(f"00000000-0000-0000-0000-{pick.randrange(9):012d}"),
                maybe('{"b": 1, "a": [1, null]}'),
                maybe("{1,2}"),
                b"\x00\x01",
                maybe(pick.randrange(-3, 4)),
                maybe(pick.randrange(-(10**12), 10**12)),
                maybe(Decimal(pick.randrange(-(10**6), 10**6)).scaleb(-2)),
                maybe(pick.choice([Decimal("NaN"), Decimal("Infinity"), Decimal("0.1"), Decimal("1.0000000004"), Decimal("-7.25"), Decimal(10) ** 12])),
                maybe(pick.choice([math.nan, math.inf, 0.1, 0.5, -2.75, 1e-300, 3.0]) if pick.random() < 0.02 else pick.random()),
                maybe(pick.choice([0.1, 0.5, 1.25])),
                maybe(str(pick.randrange(-500, 90000) / 100)),
                maybe(pick.random() < 0.5),
                maybe(pick.choice(["infinity", "0044-03-15 BC"]) if pick.random() < 0.01 else moment.date()),
                maybe(moment.replace(tzinfo=None)),
                maybe("infinity" if pick.random() < 0.01 else moment),
                maybe(pick.choice(["x", "y"])),
            )
        )
    return rows


def _plain(value: Any) -> Any:
    if isinstance(value, float):
        return "nan" if math.isnan(value) else value if math.isinf(value) else float(f"{value:.9g}")
    return value


def _sorted(rows: Any) -> list[tuple[Any, ...]]:
    return sorted((tuple(_plain(value) for value in row) for row in rows), key=repr)


class TestLiveAnswersMatchTheWholeTable(LiveCase):
    TABLES = VARIED

    def setUp(self) -> None:
        super().setUp()
        marks = ", ".join(["%s"] * 20)
        with self.admin.cursor() as cur:
            cur.executemany(f"INSERT INTO varied VALUES ({marks})", varied_rows(1500))
        self.admin.execute("CREATE TABLE places (label text PRIMARY KEY, area text); INSERT INTO places VALUES ('north', 'up'), ('south', 'down'), ('', 'none')")
        self.live = self.record(self.connect("varied", "places"))
        whole = {name: self.engine._live._whole(self.live, self.named(name)) for name in ("varied", "places")}
        self.copied = publish_tables(self.app.state.container, {self.named(name): table for name, table in whole.items()}, workspace_id="ws1")
        self.read = whole["varied"]

    def ask(self, query: dict[str, Any], zone: str = "UTC") -> None:
        ir = parse_query_ir({"table_id": self.named("varied"), "purpose": "Compare", **query})
        answers = []
        for snapshot in (self.live, self.copied):
            try:
                result, statement = self.engine.run(snapshot, ir, "sem", 500, business_timezone=zone)
                answers.append((result.columns, _sorted(result.rows), result.truncated, statement))
            except QueryValidationError as exc:
                answers.append(str(exc))
        with self.subTest(query=query, zone=zone):
            self.assertEqual(answers[0], answers[1])

    def test_every_value_arrives_as_the_database_holds_it(self) -> None:
        rows = {row["id"]: row for row in self.read.to_pylist()}
        self.assertNotIn("secret", self.read.column_names)
        for sent in varied_rows(1500):
            got = rows[sent[0]]
            self.assertEqual(got["label"], sent[1])
            self.assertEqual(got["padded"], sent[2])
            self.assertEqual(got["exact"], sent[10])
            self.assertEqual(got["is_open"], sent[15])
            self.assertEqual(got["local_at"], sent[17])
            self.assertEqual(got["small"], sent[8])
            day, zoned = sent[16], sent[18]
            self.assertEqual(got["day"], day if isinstance(day, date) else None)
            self.assertEqual(got["zoned_at"], zoned if isinstance(zoned, datetime) else None)
            self.assertEqual(got["doc"], None if sent[5] is None else '{"a": [1, null], "b": 1}')
            open_number = sent[11]
            self.assertEqual(got["open_number"], None if open_number is None or not open_number.is_finite() else open_number.quantize(Decimal("1e-9")))
            self.assertEqual(_plain(got["ratio"]), _plain(sent[12]))

    def test_totals_match_for_every_function_and_filter(self) -> None:
        for wanted in FILTERS:
            metrics = [{"alias": f"{func}_{field}", "func": func, "field_id": field} for func, field in product(FUNCS, NUMBERS)]
            metrics += [{"alias": f"{func}_{field}", "func": func, "field_id": field} for func, field in product(("count", "min", "max", "count_distinct"), ("label", "padded", "feeling", "tag", *DATES))]
            for part in range(0, len(metrics), 8):
                self.ask({"operation": "aggregate", "metrics": [*metrics[part : part + 8], {"alias": "rows", "func": "count", "field_id": "*"}], "filters": wanted})

    def test_groups_match(self) -> None:
        for field in ("label", "padded", "feeling", "tag", "doc", "parts", "is_open", "small", "exact", "narrow", "price", "day", "zoned_at", 'Odd "Name" here'):
            metrics = [{"alias": "total", "func": "sum", "field_id": "exact"}, {"alias": "mean", "func": "avg", "field_id": "whole"}, {"alias": "kinds", "func": "count_distinct", "field_id": "label"}]
            for order in ([], [{"field_id": "total", "direction": "desc"}]):
                self.ask({"operation": "aggregate", "metrics": metrics, "group_by": [field, "is_open"], "order_by": order, "filters": FILTERS[15], "limit": 400})

    def test_time_series_match_in_each_zone(self) -> None:
        for zone, field, grain, func in product(ZONES, DATES, ("day", "week", "month"), ("sum", "count", "avg", "count_distinct", "max")):
            metric = {"alias": "value", "func": func, "field_id": "exact" if func != "count_distinct" else "label"}
            self.ask({"operation": "trend", "date_field": field, "grain": grain, "metric": metric, "filters": FILTERS[9]}, zone)

    def test_periods_match_in_each_zone(self) -> None:
        periods = {"current_start": "2026-03-01", "current_end": "2026-03-31", "previous_start": "2026-02-01", "previous_end": "2026-02-28"}
        touching = {**periods, "previous_start": "2026-01-30", "previous_end": "2026-03-01"}
        for zone, field, func, dates in product(ZONES, DATES, ("sum", "count", "avg", "min", "count_distinct"), (periods, touching)):
            metric = {"alias": "value", "func": func, "field_id": "label" if func == "count_distinct" else "whole"}
            for groups in ([], ["feeling"]):
                self.ask({"operation": "compare_periods", "date_field": field, "metric": metric, "group_by": groups, **dates}, zone)

    def test_other_analyses_match(self) -> None:
        total = {"alias": "value", "func": "sum", "field_id": "exact"}
        for wanted in FILTERS:
            self.ask({"operation": "contribution_breakdown", "metric": total, "dimension_field": "label", "filters": wanted})
            self.ask({"operation": "distribution", "field_id": "exact", "filters": wanted})
            self.ask({"operation": "percentiles", "field_id": "narrow", "group_by": ["feeling"], "filters": wanted})
            self.ask({"operation": "outliers", "field_id": "whole", "filters": wanted})
            self.ask({"operation": "detail", "select_fields": ["id", "label", "zoned_at", "exact"], "order_by": [{"field_id": "id", "direction": "desc"}], "limit": 40, "filters": wanted})
        for zone, field in product(ZONES, DATES):
            self.ask({"operation": "cohort_retention", "entity_field": "tag", "date_field": field, "periods": 3}, zone)
            self.ask({"operation": "forecast", "date_field": field, "metric": total, "grain": "week", "horizon": 2}, zone)
            self.ask({"operation": "anomalies", "date_field": field, "metric": total}, zone)

    def test_a_joined_table_matches(self) -> None:
        beside = {"lookups": [{"table_id": self.named("places"), "on": "label", "key": "label"}]}
        area = f"{self.named('places')}.area"
        for wanted in FILTERS:
            self.ask({"operation": "aggregate", "metrics": [{"alias": "total", "func": "sum", "field_id": "exact"}], "group_by": [area], "filters": wanted, **beside})

    def test_the_record_counts_match(self) -> None:
        for columns in (("label",), ("label", "feeling"), ("id",), ("ratio", "zoned_at"), ("doc",)):
            self.assertEqual(self.engine.record_counts(self.live, self.named("varied"), columns), self.engine.record_counts(self.copied, self.named("varied"), columns))
        self.assertEqual(self.engine.copied_rows(self.live, self.named("varied")), 0)
        self.assertEqual(self.engine.column_facts(self.live, self.named("varied")), self.engine.column_facts(self.copied, self.named("varied")))
