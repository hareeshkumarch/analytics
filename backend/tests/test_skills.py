import hashlib
import random
import tempfile
import unittest
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from statistics import correlation, mean, median, variance
from typing import Any

import pyarrow as pa
import pyarrow.ipc as pa_ipc

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.ports.query import QueryResult
from app.bootstrap.container import build_container
from app.domain.errors import QueryValidationError
from app.domain.query_ir import parse_query_ir, query_ir_to_dict
from app.domain.query_parts import QueryIRParseError
from app.domain.seasons import NO_PATTERN, REAL_PATTERN, season_test
from app.domain.significance import Sample, compare_averages, compare_rates, link, t_critical, t_two_sided

SUM_AMOUNT = {"alias": "revenue", "func": "sum", "field_id": "amount"}


class SkillCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.artifacts = build_container(artifact_root=folder.name).artifacts

    def ask(self, tables: dict[str, pa.Table], **query: Any) -> QueryResult:
        details, artifacts = [], {}
        for name, table in tables.items():
            sink = pa.BufferOutputStream()
            with pa_ipc.new_stream(sink, table.schema) as writer:
                writer.write_table(table)
            content = sink.getvalue().to_pybytes()
            digest = hashlib.sha256(content).hexdigest()[:16]
            artifacts[name] = f"art_{digest}"
            staged = self.artifacts.stage_bytes(f"job_{digest}", f"{name}.arrow", content, "application/octet-stream")
            self.artifacts.publish_staged(f"job_{digest}", staged, artifacts[name])
            columns = [{"name": f.name, "type": str(f.type), "nullable": True} for f in table.schema]
            details.append({"name": name, "row_count": table.num_rows, "columns": columns})
        snapshot = {
            "snapshot_id": f"snap_{'_'.join(artifacts.values())}",
            "table_artifacts": artifacts,
            "table_details": details,
        }
        engine = SnapshotQueryEngine(self.artifacts, SqlGlotQueryCompiler())
        ir = parse_query_ir({"table_id": next(iter(tables)), "purpose": "p", **query})
        self.assertEqual(parse_query_ir(query_ir_to_dict(ir)), ir)
        return engine.run(snapshot, ir, "", 1000)[0]

    def refused(self, tables: dict[str, pa.Table], field: str, **query: Any) -> str:
        with self.assertRaises((QueryIRParseError, QueryValidationError)) as caught:
            self.ask(tables, **query)
        if field:
            self.assertIn(field, caught.exception.failed_fields)
        return str(caught.exception)


def cells(result: QueryResult) -> list[dict[str, Any]]:
    return [dict(zip(result.columns, row, strict=True)) for row in result.rows]


class TestStatistics(unittest.TestCase):
    def test_t_distribution_matches_scipy(self) -> None:
        for t, freedom, expected in ((2.1, 9.3, 0.06413578321087136), (0.3, 3, 0.783763292039919), (5, 200, 1.2501981277715407e-06), (12, 4, 0.000276428548502973)):
            self.assertAlmostEqual(t_two_sided(t, freedom), expected, places=12)
        self.assertAlmostEqual(t_critical(0.01, 3.5), 5.085702223091258, places=9)

    def test_averages_match_welch(self) -> None:
        found = compare_averages(Sample(25, 10.3, 4.0), Sample(40, 9.1, 9.0))
        self.assertAlmostEqual(found.p_value or 0, 0.05763401073573081, places=10)
        self.assertEqual(found.verdict, "no clear difference")

    def test_thin_and_constant_samples_give_no_interval(self) -> None:
        self.assertEqual(compare_averages(Sample(9, 5, 1), Sample(900, 1, 1)).verdict, "too little data")
        self.assertEqual(compare_averages(Sample(50, 5, 0), Sample(50, 1, 0)).verdict, "values never vary")
        self.assertEqual(compare_rates(Sample(40, 0.05, 0), Sample(40, 0.0, 0)).verdict, "too little data")

    def test_several_comparisons_need_stronger_evidence(self) -> None:
        one, other = Sample(1000, 0.13, 0), Sample(1000, 0.10, 0)
        self.assertEqual(compare_rates(one, other).verdict, "real difference")
        self.assertEqual(compare_rates(one, other, tests=5).verdict, "no clear difference")

    def test_link_names_what_the_figures_can_bear(self) -> None:
        self.assertEqual(link(0.9, 5).verdict, "too little data")
        self.assertEqual(link(None, 50).verdict, "values never vary")
        self.assertEqual(link(0.05, 100_000).verdict, "no clear link")
        self.assertEqual(link(0.8, 50, ranks=0.1).verdict, "driven by a few extreme values")
        self.assertEqual(link(0.05, 50, ranks=0.0, levels=0.95).verdict, "only a shared trend")
        self.assertEqual(link(-0.7, 50).verdict, "strong, opposite directions")


class TestCompareGroups(SkillCase):
    def visits(self) -> pa.Table:
        rng = random.Random(7)
        rows = []
        for user in range(60):
            variant, habit = ("new", 0.62) if user % 2 else ("old", 0.5)
            likes = rng.random() < habit
            for _ in range(rng.randint(30, 60)):
                rows.append((f"u{user}", variant, 1 if rng.random() < (0.9 if likes else 0.1) else 0, "yes" if likes else "no"))
        return pa.table({"user": [r[0] for r in rows], "variant": [r[1] for r in rows], "bought": [r[2] for r in rows], "likes": [r[3] for r in rows]})

    def test_repeat_visits_of_a_person_are_not_independent(self) -> None:
        table = self.visits()
        ask = {"operation": "compare_groups", "group_field": "variant", "groups": ["old", "new"], "metric": {"alias": "rate", "func": "avg", "field_id": "bought"}}
        by_row = self.ask({"visits": table}, **ask)
        naive = cells(by_row)[0]
        self.assertTrue(any("one value for each" in note for note in by_row.notes))
        fair = cells(self.ask({"visits": table}, **ask, entity_field="user"))[0]
        self.assertEqual(naive["verdict"], "real difference")
        self.assertEqual(fair["verdict"], "no clear difference")
        self.assertEqual((fair["size"], fair["baseline_size"]), (30, 30))
        means: dict[str, list[int]] = defaultdict(list)
        for user, bought in zip(table["user"].to_pylist(), table["bought"].to_pylist()):
            means[user].append(bought)
        new = [mean(v) for u, v in means.items() if int(u[1:]) % 2]
        old = [mean(v) for u, v in means.items() if not int(u[1:]) % 2]
        expected = compare_averages(Sample(30, mean(new), variance(new)), Sample(30, mean(old), variance(old)))
        self.assertAlmostEqual(fair["difference"], expected.difference)
        self.assertAlmostEqual(fair["lower"], expected.lower or 0)
        self.assertAlmostEqual(fair["p_value"], expected.p_value or 0)

    def sessions(self) -> pa.Table:
        rng = random.Random(11)
        rows = []
        for user in range(80):
            variant = "new" if user % 2 else "old"
            heavy = user in (1, 3)
            level = 11.5 if heavy else rng.gauss(10, 3)
            for _ in range(300 if heavy else rng.randint(5, 15)):
                rows.append((f"u{user}", variant, round(rng.gauss(level, 1), 2)))
        return pa.table({"user": [r[0] for r in rows], "variant": [r[1] for r in rows], "revenue": [r[2] for r in rows]})

    def test_a_ratio_of_totals_is_tested_over_people_not_sessions(self) -> None:
        table = self.sessions()
        ask = {"operation": "compare_groups", "group_field": "variant", "groups": ["old", "new"]}
        naive = cells(self.ask({"s": table}, **ask, metric={"alias": "revenue", "func": "avg", "field_id": "revenue"}))[0]
        ratio = self.ask({"s": table}, **ask, metric={"alias": "revenue", "func": "sum", "field_id": "revenue"}, per={"func": "count", "field_id": "*"}, entity_field="user")
        row = cells(ratio)[0]
        self.assertEqual(naive["verdict"], "real difference")
        self.assertEqual(row["verdict"], "no clear difference")
        self.assertEqual((row["size"], row["baseline_size"]), (40, 40))
        self.assertTrue(any("ratio of totals" in note for note in ratio.notes))
        totals: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
        for user, revenue in zip(table["user"].to_pylist(), table["revenue"].to_pylist()):
            totals[user][0] += revenue
            totals[user][1] += 1

        def sample(odd: int) -> Sample:
            people = [v for u, v in totals.items() if int(u[1:]) % 2 == odd]
            r = sum(y for y, _ in people) / sum(x for _, x in people)
            mean_x = sum(x for _, x in people) / len(people)
            return Sample(len(people), r, variance([y - r * x for y, x in people]) / mean_x**2)

        expected = compare_averages(sample(1), sample(0))
        self.assertAlmostEqual(row["value"], sample(1).mean)
        self.assertAlmostEqual(row["difference"], expected.difference)
        self.assertAlmostEqual(row["upper"], expected.upper or 0)

    def test_a_ratio_needs_people_and_a_total(self) -> None:
        table = self.sessions()
        ask = {"operation": "compare_groups", "group_field": "variant", "groups": ["old", "new"], "per": {"func": "count", "field_id": "*"}}
        self.refused({"s": table}, "per", **ask, metric={"alias": "r", "func": "avg", "field_id": "revenue"})
        self.refused({"s": table}, "per", **ask, metric={"alias": "r", "func": "avg", "field_id": "revenue"}, entity_field="user")
        empty = {**ask, "per": {"func": "sum", "field_id": "revenue"}, "filters": [{"field_id": "revenue", "op": "lt", "value": -1000}]}
        self.refused({"s": table}, "", **empty, metric={"alias": "r", "func": "sum", "field_id": "revenue"}, entity_field="user")

    def test_success_compares_how_often_a_condition_holds(self) -> None:
        table = pa.table({"channel": ["web"] * 400 + ["store"] * 400, "status": ["refunded"] * 40 + ["REFUNDED"] * 20 + ["paid"] * 340 + ["refunded"] * 20 + [None] + ["paid"] * 379})
        row = cells(
            self.ask(
                {"orders": table},
                operation="compare_groups",
                group_field="channel",
                groups=["store", "web"],
                success=[{"field_id": "status", "op": "in", "value": ["refunded", "REFUNDED"]}],
            )
        )[0]
        self.assertEqual((row["value"], row["baseline_value"], row["verdict"]), (0.15, 0.05, "real difference"))
        self.assertAlmostEqual(row["relative_difference"], 2.0)

    def test_groups_that_share_people_are_refused_or_reported(self) -> None:
        people = [f"p{n}" for n in range(200)]
        shared = pa.table({"who": people + people, "side": ["a"] * 200 + ["b"] * 200, "v": [float(n % 7) for n in range(400)]})
        ask = {"operation": "compare_groups", "group_field": "side", "groups": ["a", "b"], "entity_field": "who", "metric": {"alias": "v", "func": "sum", "field_id": "v"}}
        self.assertIn("more than one of these groups", self.refused({"t": shared}, "", **ask))
        few = pa.table({"who": [*people, "p0"], "side": ["a" if n % 2 else "b" for n in range(200)] + ["a"], "v": [float(n % 7) for n in range(201)]})
        result = self.ask({"t": few}, **ask)
        self.assertEqual(cells(result)[0]["size"] + cells(result)[0]["baseline_size"], 199)
        self.assertIn("1 who values", result.notes[0])

    def test_unknown_group_and_bad_arguments(self) -> None:
        table = {"visits": self.visits()}
        metric = {"alias": "rate", "func": "avg", "field_id": "bought"}
        base = {"operation": "compare_groups", "group_field": "variant", "groups": ["old", "new"], "metric": metric}
        self.assertIn("'newer'", self.refused(table, "groups", **{**base, "groups": ["old", "newer"]}))
        self.refused(table, "groups", **{**base, "groups": ["old"]})
        self.refused(table, "metric", **{**base, "metric": {**metric, "func": "sum"}})
        self.refused(table, "metric", **{**base, "metric": {**metric, "field_id": "likes"}})
        self.refused(table, "success", **base, success=[{"field_id": "likes", "op": "eq", "value": "yes"}])


class TestCorrelation(SkillCase):
    def days(self, count: int, seed: int = 3, last: int = 0) -> pa.Table:
        rng = random.Random(seed)
        start = date(2024, 1, 1)
        rows = [(start + timedelta(days=n), 100 + n * 2 + rng.gauss(0, 8), 50 + n + rng.gauss(0, 8)) for n in range(count + last)]
        return pa.table({"day": [r[0] for r in rows], "spend": [r[1] for r in rows], "sales": [r[2] for r in rows]})

    METRICS = [{"alias": "spend", "func": "sum", "field_id": "spend"}, {"alias": "sales", "func": "sum", "field_id": "sales"}]

    def test_two_growing_series_are_not_a_link(self) -> None:
        table = self.days(200)
        row = cells(self.ask({"t": table}, operation="correlation", metrics=self.METRICS, date_field="day", grain="day"))[0]
        spend, sales = table["spend"].to_pylist(), table["sales"].to_pylist()
        self.assertAlmostEqual(row["correlation_of_levels"], correlation(spend, sales))
        steps = [[b - a for a, b in zip(v, v[1:])] for v in (spend, sales)]
        self.assertAlmostEqual(row["correlation"], correlation(*steps))
        self.assertEqual((row["points"], row["verdict"]), (199, "only a shared trend"))

    def test_changes_skip_gaps_and_unfinished_periods(self) -> None:
        table = self.days(366 + 10)
        kept = [n for n, day in enumerate(table["day"].to_pylist()) if day.month != 5]
        row = cells(self.ask({"t": table.take(kept)}, operation="correlation", metrics=self.METRICS, date_field="day", grain="month"))[0]
        self.assertEqual(row["points"], 9)
        self.assertEqual(row["verdict"], "too little data")

    def test_a_table_with_one_row_per_period_has_no_unfinished_one(self) -> None:
        monday = date(2026, 1, 5)
        days = [monday + timedelta(days=7 * n) for n in range(15)]
        table = pa.table({"week": days, "spend": [float(n * n % 7) for n in range(15)], "signups": [float(n * 5 % 11) for n in range(15)], "who": ["a"] * 15})
        metrics = [{"alias": name, "func": "sum", "field_id": name} for name in ("spend", "signups")]
        self.assertEqual(cells(self.ask({"w": table}, operation="correlation", metrics=metrics, date_field="week", grain="week"))[0]["points"], 14)
        counted = cells(self.ask({"w": table}, operation="new_vs_returning", entity_field="who", date_field="week", grain="week"))
        self.assertTrue(all(row["complete"] for row in counted))
        monthly = cells(self.ask({"w": table}, operation="new_vs_returning", entity_field="who", date_field="week", grain="month"))
        self.assertFalse(monthly[-1]["complete"])

    def test_one_extreme_value_does_not_make_a_link(self) -> None:
        rng = random.Random(1)
        x, y = [rng.random() for _ in range(80)] + [100.0], [rng.random() for _ in range(80)] + [100.0]
        metrics = [{"alias": a, "func": "avg", "field_id": a} for a in ("x", "y")]
        row = cells(self.ask({"t": pa.table({"x": x, "y": y})}, operation="correlation", metrics=metrics))[0]
        self.assertGreater(row["correlation"], 0.99)
        self.assertEqual(row["verdict"], "driven by a few extreme values")

    def test_per_entity_points_and_every_pair(self) -> None:
        rng = random.Random(5)
        rows = [(f"c{n % 40}", rng.random(), rng.random(), n % 40) for n in range(400)]
        table = pa.table({"who": [r[0] for r in rows], "a": [r[1] for r in rows], "b": [r[2] for r in rows], "size": [r[3] for r in rows]})
        metrics = [{"alias": "orders", "func": "count", "field_id": "*"}, *({"alias": f, "func": "sum", "field_id": f} for f in ("a", "size"))]
        found = cells(self.ask({"t": table}, operation="correlation", metrics=metrics, entity_field="who"))
        self.assertEqual([(r["measure"], r["other_measure"]) for r in found], [("orders", "a"), ("orders", "size"), ("a", "size")])
        self.assertEqual(found[0]["verdict"], "values never vary")

    def test_bad_arguments(self) -> None:
        table = {"t": self.days(20)}
        self.refused(table, "metrics", operation="correlation", metrics=self.METRICS[:1], date_field="day")
        self.refused(table, "metrics", operation="correlation", metrics=self.METRICS)
        self.refused(table, "grain", operation="correlation", metrics=[{**m, "func": "avg"} for m in self.METRICS], grain="month")
        self.refused(table, "metrics", operation="correlation", metrics=[self.METRICS[0], self.METRICS[0]], date_field="day")


class TestConcentration(SkillCase):
    def test_shares_match_a_plain_ranking(self) -> None:
        rng = random.Random(11)
        rows = [(f"c{rng.randrange(150)}", round(rng.paretovariate(1.2), 2)) for _ in range(900)] + [(None, 5000.0)]
        table = pa.table({"customer": [r[0] for r in rows], "amount": [r[1] for r in rows]})
        result = self.ask({"orders": table}, operation="concentration", entity_field="customer", metric=SUM_AMOUNT, top_shares=[0.1, 0.07])
        totals: Counter[str] = Counter()
        for customer, amount in rows[:-1]:
            totals[customer] += amount
        ranked = sorted(totals.values(), reverse=True)
        found = cells(result)
        self.assertEqual([row["top_share"] for row in found], [0.07, 0.1])
        for row, count in zip(found, (-(-len(ranked) * 7 // 100), -(-len(ranked) // 10))):
            self.assertEqual(row["entities"], count)
            self.assertAlmostEqual(row["share_of_total"], sum(ranked[:count]) / sum(ranked))
        needed = next(n for n in range(1, len(ranked) + 1) if sum(ranked[:n]) >= 0.8 * sum(ranked))
        self.assertEqual(found[0]["entities_for_80_percent"], needed)
        self.assertEqual(found[0]["without_entity"], 5000.0)
        self.assertIn("without a customer", result.notes[0])

    def test_a_total_that_is_not_positive_is_refused(self) -> None:
        table = pa.table({"customer": ["a", "b"], "amount": [-5.0, 2.0]})
        self.assertIn("zero or negative", self.refused({"t": table}, "", operation="concentration", entity_field="customer", metric=SUM_AMOUNT))
        self.refused({"t": table}, "top_shares", operation="concentration", entity_field="customer", metric=SUM_AMOUNT, top_shares=[1.5])
        self.refused({"t": table}, "metric", operation="concentration", entity_field="customer", metric={**SUM_AMOUNT, "func": "avg"})


class TestRfmSegments(SkillCase):
    def test_segments_count_orders_not_lines_and_keep_ties_together(self) -> None:
        rng = random.Random(4)
        rows = []
        for order in range(700):
            who, day = f"c{int(rng.paretovariate(0.9)) % 130}", date(2025, 1, 1) + timedelta(days=rng.randrange(300))
            rows += [(who, f"o{order}", day, round(rng.uniform(5, 90), 2)) for _ in range(rng.randint(1, 6))]
        table = pa.table({name: [r[n] for r in rows] for n, name in enumerate(("customer", "order", "day", "amount"))})
        found = cells(self.ask({"t": table}, operation="rfm_segments", entity_field="customer", date_field="day", metric=SUM_AMOUNT, order_field="order"))
        people: dict[str, tuple[date, set[str], float]] = {}
        for who, order_id, day, amount in rows:
            last, orders, total = people.get(who, (date.min, set(), 0.0))
            people[who] = (max(last, day), orders | {order_id}, total + amount)
        now = max(r[2] for r in rows)

        def scores(values: dict[str, Any]) -> dict[str, int]:
            ordered = sorted(values.values())
            return {k: min(5, 1 + int(5 * ordered.index(v) / (len(ordered) - 1))) for k, v in values.items()}

        r, f, m = (scores({k: pick(v) for k, v in people.items()}) for pick in (lambda v: v[0], lambda v: len(v[1]), lambda v: v[2]))
        names: Counter[str] = Counter()
        for who in people:
            big = f[who] + m[who] >= 8
            recent = "best customers" if big else "recent smaller buyers"
            slowing = "big buyers slowing down" if big else "smaller buyers slowing down"
            quiet = "big buyers gone quiet" if big else "smaller buyers gone quiet"
            names[recent if r[who] >= 4 else slowing if r[who] == 3 else quiet] += 1
        self.assertEqual({row["segment"]: row["entities"] for row in found}, dict(names))
        self.assertAlmostEqual(sum(row["share_of_total"] for row in found), 1.0)
        self.assertEqual({row["as_of"] for row in found}, {now})

    def test_as_of_ignores_later_orders(self) -> None:
        table = pa.table({"customer": ["a", "a", "b"], "day": [date(2025, 1, 1), date(2025, 6, 1), date(2025, 1, 5)], "amount": [1.0, 9.0, 2.0]})
        result = self.ask({"t": table}, operation="rfm_segments", entity_field="customer", date_field="day", metric=SUM_AMOUNT, as_of="2025-01-31")
        self.assertEqual(sum(row["revenue"] for row in cells(result)), 3.0)
        self.assertIn("Only 2", result.notes[0])


class TestBoughtTogether(SkillCase):
    def baskets(self) -> list[tuple[str, str]]:
        rng = random.Random(9)
        lines = []
        for order in range(3000):
            items = {"bag"} | ({"bread"} if rng.random() < 0.7 else set())
            items |= {"milk"} if rng.random() < 0.6 else set()
            if rng.random() < 0.05:
                items |= {"pasta"} | ({"pesto"} if rng.random() < 0.6 else set())
            items |= {"pesto"} if rng.random() < 0.01 else set()
            lines += [(f"o{order}", item) for item in sorted(items) for _ in range(rng.randint(1, 3))]
        return lines

    def test_ranked_by_what_chance_can_not_explain(self) -> None:
        lines = self.baskets()
        table = pa.table({"order": [line[0] for line in lines], "item": [line[1] for line in lines]})
        found = cells(self.ask({"t": table}, operation="bought_together", basket_field="order", item_field="item"))
        baskets: dict[str, set[str]] = defaultdict(set)
        for order, item in lines:
            baskets[order].add(item)
        both = sum(1 for items in baskets.values() if {"pasta", "pesto"} <= items)
        pasta, pesto = (sum(1 for items in baskets.values() if name in items) for name in ("pasta", "pesto"))
        top = found[0]
        self.assertEqual((top["item"], top["other_item"], top["baskets_together"], top["verdict"]), ("pasta", "pesto", both, "together more than chance"))
        self.assertAlmostEqual(top["lift"], both * len(baskets) / (pasta * pesto))
        popular = next(row for row in found if row["item"] == "bread" and row["other_item"] == "milk")
        self.assertGreater(popular["baskets_together"], both * 5)
        self.assertEqual(popular["verdict"], "no clear link")

    def test_too_many_pairs_and_bad_arguments(self) -> None:
        wide = pa.table({"order": ["o"] * 4000, "item": [f"i{n}" for n in range(4000)]})
        self.assertIn("coarser item_field", self.refused({"t": wide}, "", operation="bought_together", basket_field="order", item_field="item"))
        self.refused({"t": wide}, "item_field", operation="bought_together", basket_field="order", item_field="order")
        self.refused({"t": wide}, "min_baskets", operation="bought_together", basket_field="order", item_field="item", min_baskets=0)


class TestTimeBetween(SkillCase):
    def tickets(self) -> list[tuple[str, date, date | None]]:
        rng = random.Random(2)
        last = date(2026, 3, 31)
        rows = []
        for n in range(500):
            opened = date(2026, 1, 1) + timedelta(days=rng.randrange(90))
            closed = opened + timedelta(days=rng.randrange(1, 60))
            rows.append(("chat" if n % 3 else "email", opened, closed if closed <= last else None))
        return rows

    def test_open_tickets_count_towards_the_median(self) -> None:
        rows = self.tickets()
        table = pa.table({"channel": [r[0] for r in rows], "opened": [r[1] for r in rows], "closed": pa.array([r[2] for r in rows], pa.date32())})
        row = cells(self.ask({"t": table}, operation="time_between", between="dates", date_field="opened", end_date_field="closed"))[0]
        until = max(d for r in rows for d in r[1:] if d is not None)
        lengths = [(((r[2] or until) - r[1]).days, r[2] is not None) for r in rows]
        left, expected = 1.0, None
        for length in sorted({n for n, _ in lengths}):
            risk = sum(1 for n, _ in lengths if n >= length)
            left *= 1 - sum(1 for n, done in lengths if done and n == length) / risk
            if left <= 0.5:
                expected = length
                break
        self.assertEqual(row["median"], expected)
        self.assertEqual(row["median_finished"], median(n for n, done in lengths if done))
        self.assertLess(row["median_finished"], row["median"])
        self.assertEqual((row["finished"], row["still_open"]), (sum(d for _, d in lengths), sum(not d for _, d in lengths)))
        grouped = cells(self.ask({"t": table}, operation="time_between", between="dates", date_field="opened", end_date_field="closed", group_by=["channel"]))
        self.assertEqual([r["channel"] for r in grouped], ["chat", "email"])

    def test_orders_with_several_lines_are_one_purchase(self) -> None:
        table = pa.table(
            {
                "who": ["a", "a", "a", "b", "b", "c", "a"],
                "order": ["1", "1", "2", "3", "4", "5", "6"],
                "day": [date(2026, 1, 1), date(2026, 1, 1), date(2026, 1, 11), date(2026, 1, 1), date(2026, 1, 5), date(2026, 1, 1), date(2026, 1, 21)],
            }
        )
        ask = {"operation": "time_between", "date_field": "day", "entity_field": "who", "order_field": "order"}
        first = cells(self.ask({"t": table}, between="first_two", **ask))[0]
        self.assertEqual((first["finished"], first["still_open"], first["average_finished"]), (2, 1, 7.0))
        every = cells(self.ask({"t": table}, between="next", **ask))[0]
        self.assertEqual((every["finished"], every["still_open"], every["average_finished"]), (3, 3, 8.0))
        later = cells(self.ask({"t": table}, between="next", starting_from="2026-01-05", starting_to="2026-01-11", **ask))[0]
        self.assertEqual((later["finished"], later["still_open"]), (1, 1))

    def test_steps_read_mixed_offsets_as_instants(self) -> None:
        table = pa.table(
            {
                "user": ["a", "a", "b", "b", "c"],
                "event": ["view", "buy", "buy", "view", "view"],
                "at": ["2026-03-01T10:00:00Z", "2026-03-01T17:30:00+05:30", "2026-03-01T09:00:00Z", "2026-03-01T10:00:00Z", "2026-03-02T10:00:00Z"],
            }
        )
        ask = {"operation": "time_between", "between": "steps", "date_field": "at", "entity_field": "user", "step_field": "event", "steps": ["view", "buy"]}
        row = cells(self.ask({"t": table}, unit="hour", **ask))[0]
        self.assertEqual((row["finished"], row["still_open"], row["average_finished"]), (1, 2, 2.0))

    def test_wrong_requests_say_what_to_change(self) -> None:
        table = {"t": pa.table({"who": ["a", "a"], "day": [date(2026, 1, 1), date(2026, 1, 3)], "end": [date(2025, 1, 1), None]})}
        ask = {"operation": "time_between", "date_field": "day"}
        message = self.refused(table, "day", **ask, between="next", entity_field="who", filters=[{"field_id": "day", "op": "gte", "value": "2026-01-02"}])
        self.assertIn("starting_from", message)
        self.refused(table, "end_date_field", **ask, between="dates")
        self.refused(table, "entity_field", **ask, between="dates", end_date_field="end", entity_field="who")
        self.refused(table, "unit", **ask, between="dates", end_date_field="end", unit="hour")
        self.refused(table, "between", **ask, between="orders")
        result = self.ask(table, **ask, between="dates", end_date_field="end")
        self.assertEqual(cells(result)[0]["left_out"], 1)
        self.assertTrue(any("end before they start" in note for note in result.notes))


class TestNewVsReturning(SkillCase):
    def test_counts_match_each_customers_own_history(self) -> None:
        rng = random.Random(8)
        rows = [(f"c{rng.randrange(120)}", date(2025, 1, 1) + timedelta(days=rng.randrange(300)), float(rng.randrange(1, 50))) for _ in range(500)]
        table = pa.table({"customer": [r[0] for r in rows], "day": [r[1] for r in rows], "amount": [r[2] for r in rows]})
        result = self.ask({"t": table}, operation="new_vs_returning", entity_field="customer", date_field="day", metric=SUM_AMOUNT, starting_from="2025-03-01", starting_to="2025-05-31")
        months: dict[str, set[int]] = defaultdict(set)
        for who, day, _ in rows:
            months[who].add(day.month)
        expected = []
        for month in (3, 4, 5):
            here = {who for who, seen in months.items() if month in seen}
            new = {who for who in here if min(months[who]) == month}
            kept = {who for who in here if month - 1 in months[who]}
            before = {who for who, seen in months.items() if month - 1 in seen}
            spent = sum(amount for who, day, amount in rows if day.month == month and who in new)
            expected.append((date(2025, month, 1), len(here), len(new), len(kept), len(here) - len(new) - len(kept), len(before - here), len(before - here) / len(before), spent))
        self.assertEqual([row[:8] for row in result.rows], expected)
        self.assertEqual(result.notes, ())

    def test_date_filters_are_refused_and_the_edges_are_named(self) -> None:
        table = {"t": pa.table({"customer": ["a", "a", "b"], "day": [date(2025, 1, 3), date(2025, 2, 3), date(2025, 2, 10)]})}
        ask = {"operation": "new_vs_returning", "entity_field": "customer", "date_field": "day"}
        self.assertIn("starting_from", self.refused(table, "day", **ask, filters=[{"field_id": "day", "op": "gte", "value": "2025-02-01"}]))
        result = self.ask(table, **ask)
        self.assertEqual([row["complete"] for row in cells(result)], [True, False])
        self.assertEqual(len(result.notes), 2)
        self.refused(table, "starting_from", **ask, starting_from="2025-03-01", starting_to="2025-02-01")


class TestWhatIf(SkillCase):
    TABLE = pa.table({"channel": ["web", "web", "store", None], "amount": [100.0, 50.0, 400.0, 10.0], "visits": [10, 40, 20, 5]})

    def test_a_change_to_one_part_moves_the_whole_by_its_weight(self) -> None:
        changes = [{"driver": "volume", "value": "web", "percent": 20}, {"driver": "rate", "percent": -10}]
        found = cells(self.ask({"t": self.TABLE}, operation="what_if", metric=SUM_AMOUNT, dimension_field="channel", changes=changes))
        self.assertEqual(found[0]["channel"], "(all)")
        self.assertAlmostEqual(found[0]["scenario"], (150 * 1.2 + 410) * 0.9)
        web = next(row for row in found if row["channel"] == "web")
        self.assertAlmostEqual(web["growth"], 1.2 * 0.9 - 1)
        self.assertAlmostEqual(web["scenario_volume"], 2.4)

    def test_a_blended_rate_moves_with_the_mix(self) -> None:
        found = cells(
            self.ask(
                {"t": self.TABLE},
                operation="what_if",
                metric=SUM_AMOUNT,
                per={"func": "sum", "field_id": "visits"},
                dimension_field="channel",
                changes=[{"driver": "volume", "value": "web", "percent": 100}],
            )
        )
        self.assertAlmostEqual(found[0]["baseline_rate"], 560 / 75)
        self.assertAlmostEqual(found[0]["scenario_rate"], 710 / 125)

    def test_changes_in_two_columns_multiply_where_they_meet(self) -> None:
        table = pa.table(
            {
                "channel": ["web", "web", "store", "store", "web"],
                "region": ["North", "South", "North", "South", None],
                "amount": [100.0, 200.0, 300.0, 400.0, 50.0],
            }
        )
        changes = [{"driver": "volume", "field_id": "channel", "value": "web", "percent": 10}, {"driver": "rate", "field_id": "region", "value": "North", "percent": -5}]
        result = self.ask({"t": table}, operation="what_if", metric=SUM_AMOUNT, changes=changes)
        found = cells(result)
        by = {(row["column"], row["part"]): row for row in found}
        expected = {
            ("web", "North"): 100 * 1.1 * 0.95,
            ("web", "South"): 200 * 1.1,
            ("store", "North"): 300 * 0.95,
            ("store", "South"): 400.0,
            ("web", None): 50 * 1.1,
        }
        whole = sum(expected.values())
        self.assertEqual(found[0]["column"], "(all)")
        self.assertAlmostEqual(by[("(all)", "(all)")]["scenario"], whole)
        two_runs_added = 1050 + 0.1 * (100 + 200 + 50) - 0.05 * (100 + 300)
        self.assertNotAlmostEqual(two_runs_added, whole)
        self.assertAlmostEqual(by[("channel", "web")]["scenario"], expected[("web", "North")] + expected[("web", "South")] + expected[("web", None)])
        self.assertAlmostEqual(by[("region", "North")]["scenario"], expected[("web", "North")] + expected[("store", "North")])
        self.assertAlmostEqual(by[("region", "(blank)")]["scenario"], expected[("web", None)])
        for column in ("channel", "region"):
            self.assertAlmostEqual(sum(row["scenario"] for row in found if row["column"] == column), whole)
        self.refused({"t": table}, "", operation="what_if", metric=SUM_AMOUNT, changes=[*changes[:1], {"driver": "rate", "field_id": "region", "value": "East", "percent": 5}])
        self.refused({"t": table}, "changes", operation="what_if", metric=SUM_AMOUNT, changes=[{"driver": "rate", "field_id": "region", "percent": 5}])

    def test_wrong_requests(self) -> None:
        ask = {"operation": "what_if", "metric": SUM_AMOUNT, "dimension_field": "channel"}
        self.assertIn("'Web'", self.refused({"t": self.TABLE}, "", **ask, changes=[{"driver": "volume", "value": "Web", "percent": 5}]))
        self.refused({"t": self.TABLE}, "changes", **ask, changes=[{"driver": "price", "percent": 5}])
        self.refused({"t": self.TABLE}, "changes", **ask, changes=[{"driver": "rate", "percent": 5}, {"driver": "rate", "percent": 6}])
        count = {"alias": "orders", "func": "count", "field_id": "*"}
        self.refused({"t": self.TABLE}, "per", operation="what_if", metric=count, changes=[{"driver": "rate", "percent": 5}])
        self.refused({"t": self.TABLE}, "dimension_field", operation="what_if", metric=count, changes=[{"driver": "volume", "value": "web", "percent": 5}])


class TestCompareYear(SkillCase):
    def sales(self) -> pa.Table:
        days = [date(2024, 11, 1) + timedelta(days=n) for n in range(592)]
        return pa.table({"day": days, "amount": [float(1 + n % 5) for n in range(len(days))]})

    def test_an_unfinished_month_is_compared_with_the_same_days(self) -> None:
        table = self.sales()
        rows = list(zip(table["day"].to_pylist(), table["amount"].to_pylist()))
        last = rows[-1][0]
        self.assertEqual(last, date(2026, 6, 15))
        found = cells(
            self.ask({"t": table}, operation="trend", date_field="day", metric=SUM_AMOUNT, grain="month", window=1, compare_year=True, starting_from="2026-05-01")
        )

        def total(year: int, month: int, day: int = 31) -> float:
            return sum(v for d, v in rows if (d.year, d.month) == (year, month) and d.day <= day)

        self.assertEqual([(r["period"], r["revenue"], r["year_ago"], r["complete"]) for r in found], [
            (date(2026, 5, 1), total(2026, 5), total(2025, 5), True),
            (date(2026, 6, 1), total(2026, 6), total(2025, 6, 15), False),
        ])
        self.assertAlmostEqual(found[1]["growth_on_year"], total(2026, 6) / total(2025, 6, 15) - 1)

    def test_no_year_before_is_blank_and_a_lower_bound_is_refused(self) -> None:
        table = {"t": self.sales()}
        ask = {"operation": "trend", "date_field": "day", "metric": SUM_AMOUNT, "grain": "quarter", "compare_year": True}
        found = cells(self.ask(table, **ask))
        self.assertIsNone(found[0]["year_ago"])
        self.assertIsNotNone(found[4]["year_ago"])
        self.assertIn("starting_from", self.refused(table, "day", **ask, filters=[{"field_id": "day", "op": "gte", "value": "2026-01-01"}]))
        later = cells(self.ask(table, **{**ask, "compare_year": False}, starting_from="2026-01-01"))
        self.assertTrue(later and all(str(row["period"]) >= "2026-01-01" for row in later))


class TestTextDates(SkillCase):
    def test_every_dated_skill_counts_dates_it_can_not_read(self) -> None:
        table = pa.table(
            {
                "who": ["a", "a", "b", "b"],
                "at": ["2026-01-05T10:00:00Z", "2026-02-05T23:00:00+05:30", "2026-02-07T00:00:00Z", "soon"],
                "amount": [1.0, 2.0, 3.0, 4.0],
            }
        )
        dated = {"date_field": "at", "entity_field": "who"}
        for query in (
            {"operation": "rfm_segments", "metric": SUM_AMOUNT, **dated},
            {"operation": "new_vs_returning", **dated},
            {"operation": "time_between", "between": "next", **dated},
            {"operation": "correlation", "date_field": "at", "metrics": [SUM_AMOUNT, {"alias": "n", "func": "count", "field_id": "*"}]},
            {"operation": "trend", "date_field": "at", "metric": SUM_AMOUNT, "compare_year": True},
        ):
            with self.subTest(query["operation"]):
                self.assertEqual({row["unreadable_dates"] for row in cells(self.ask({"t": table}, **query))}, {1})

    def test_datetimes_measure_hours(self) -> None:
        table = pa.table({"start": [datetime(2026, 1, 1, 8), datetime(2026, 1, 1, 9)], "end": [datetime(2026, 1, 1, 10), datetime(2026, 1, 2, 9)]})
        row = cells(self.ask({"t": table}, operation="time_between", between="dates", date_field="start", end_date_field="end", unit="hour"))[0]
        self.assertEqual(row["average_finished"], 13.0)


def daily(days: int, lift: dict[int, float], growth: float, seed: int, start: date = date(2026, 1, 5)) -> pa.Table:
    rng = random.Random(seed)
    rows = []
    for at in range(days):
        day = start + timedelta(days=at)
        for _ in range(rng.randint(3, 6)):
            rows.append((day, round(20 + growth * at + lift.get(day.weekday(), 0.0) + rng.gauss(0, 6), 2)))
    return pa.table({"day": [r[0] for r in rows], "amount": [r[1] for r in rows]})


class TestSeasonPattern(SkillCase):
    def pattern(self, table: pa.Table, **query: Any) -> QueryResult:
        return self.ask({"sales": table}, operation="season_pattern", date_field="day", metric={"alias": "revenue", "func": "sum", "field_id": "amount"}, **query)

    def test_a_weekend_lift_is_found_on_a_growing_series(self) -> None:
        result = self.pattern(daily(84, {5: 25.0, 6: 25.0}, 0.4, 3))
        rows = {row["part"]: row for row in cells(result)}
        self.assertEqual(list(rows), ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"])
        self.assertEqual({row["verdict"] for row in rows.values()}, {REAL_PATTERN})
        weekend = [rows[name]["effect"] for name in ("Saturday", "Sunday")]
        self.assertTrue(all(effect > 0 for effect in weekend))
        self.assertTrue(all(rows[name]["effect"] < 0 for name in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")))
        self.assertAlmostEqual(sum(row["effect"] for row in rows.values()), 0.0, places=6)
        self.assertEqual({row["periods"] for row in rows.values()}, {12})

    def test_a_growing_series_without_a_cycle_shows_none(self) -> None:
        rows = cells(self.pattern(daily(84, {}, 0.4, 5)))
        self.assertEqual({row["verdict"] for row in rows}, {NO_PATTERN})

    def test_two_full_cycles_are_needed(self) -> None:
        message = self.refused({"sales": daily(13, {5: 25.0}, 0.0, 1)}, "cycle", operation="season_pattern", date_field="day")
        self.assertIn("two full weeks", message)

    def test_a_part_month_at_either_end_is_left_out(self) -> None:
        table = daily(800, {}, 0.0, 2, start=date(2024, 1, 15))
        result = self.pattern(table, cycle="month_of_year")
        notes = " ".join(result.notes)
        self.assertIn("The first month in the data is not whole", notes)
        self.assertIn("The last month in the data is not over", notes)
        self.assertEqual(sum(row["periods"] for row in cells(result)), 25)

    def test_an_average_is_refused(self) -> None:
        self.refused({"sales": daily(30, {}, 0.0, 1)}, "metric", operation="season_pattern", date_field="day", metric={"alias": "a", "func": "avg", "field_id": "amount"})

    def test_chance_marks_about_one_series_in_twenty(self) -> None:
        for echo, growth in ((0.0, 0.0), (0.6, 0.5)):
            rng, found = random.Random(9), 0
            for _ in range(300):
                values, noise = [], 0.0
                for at in range(70):
                    noise = echo * noise + rng.gauss(0, 1)
                    values.append(50 + growth * at + noise)
                found += season_test(values, [at % 7 for at in range(70)], 7).verdict == REAL_PATTERN
            self.assertLess(abs(found / 300 - 0.05), 0.035, (echo, growth))

    def test_the_effects_match_an_ordinary_fit_when_nothing_echoes(self) -> None:
        values = [10 + 0.5 * at + (4 if at % 4 == 1 else 0) - (2 if at % 4 == 3 else 0) for at in range(16)]
        season = season_test(values, [at % 4 for at in range(16)], 4)
        self.assertEqual([round(part.effect, 6) for part in season.parts], [-0.5, 3.5, -0.5, -2.5])
        self.assertAlmostEqual(season.trend, 0.5)
        self.assertLess(season.p_value or 1.0, 1e-10)


if __name__ == "__main__":
    unittest.main()
