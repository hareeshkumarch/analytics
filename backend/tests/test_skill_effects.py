import random
import unittest
from collections import defaultdict
from datetime import date, timedelta
from statistics import correlation, mean, variance
from typing import Any

import pyarrow as pa

from app.domain.series_link import changes, independent_points, ranks
from app.domain.significance import f_upper, link
from tests.test_skills import SUM_AMOUNT, SkillCase, cells


def summed(*fields: str) -> list[dict[str, Any]]:
    return [{"alias": field, "func": "sum", "field_id": field} for field in fields]


class TestSeriesStatistics(unittest.TestCase):
    def test_f_distribution_matches_scipy(self) -> None:
        self.assertAlmostEqual(f_upper(2.5, 3, 40), 0.07325435201794983, places=12)
        self.assertAlmostEqual(f_upper(9, 1, 200), 0.003043047113905905, places=12)

    def test_changes_need_both_neighbours_and_ties_share_a_rank(self) -> None:
        self.assertEqual(changes({1: 5.0, 2: 7.0, 4: 1.0, 5: 0.0}), {2: 2.0, 5: -1.0})
        self.assertEqual(ranks([3.0, 1.0, 3.0, 2.0]), [3.5, 1.0, 3.5, 2.0])

    def test_series_that_echo_themselves_hold_fewer_independent_points(self) -> None:
        rng = random.Random(4)
        noise = [[rng.gauss(0, 1) for _ in range(404)] for _ in range(2)]
        plain = [dict(enumerate(values[:400])) for values in noise]
        smooth = [{at: sum(values[at : at + 5]) for at in range(400)} for values in noise]
        self.assertGreater(independent_points(plain[0], plain[1], 400), 300)
        self.assertLess(independent_points(smooth[0], smooth[1], 400), 200)
        self.assertEqual(link(0.5, 40).verdict, "moderate, same direction")
        self.assertEqual(link(0.5, 40, independent=8).verdict, "no clear link")


class TestDelay(SkillCase):
    def weeks(self, delay: int, effect: float) -> pa.Table:
        rng = random.Random(21)
        monday = date(2023, 1, 2)
        spend = [500 + 6 * n + rng.gauss(0, 60) for n in range(130)]
        signups = [200 + 5 * n + effect * (spend[n - delay] - 500 - 6 * (n - delay) if n >= delay else 0) + rng.gauss(0, 12) for n in range(130)]
        return pa.table({"week": [monday + timedelta(days=7 * n) for n in range(130)], "spend": spend, "signups": signups})

    def test_the_delay_that_was_put_in_is_the_one_marked(self) -> None:
        table = self.weeks(3, 0.5)
        ask = {"operation": "correlation", "metrics": summed("spend", "signups"), "date_field": "week", "grain": "week"}
        found = cells(self.ask({"w": table}, **ask, max_delay=6))
        self.assertEqual([row["periods_later"] for row in found], list(range(7)))
        self.assertEqual([row["periods_later"] for row in found if row["strongest"]], [3])
        spend, signups = ([b - a for a, b in zip(v, v[1:])] for v in (table["spend"].to_pylist(), table["signups"].to_pylist()))
        self.assertAlmostEqual(found[3]["correlation"], correlation(spend[:-3], signups[3:]))
        self.assertEqual(found[3]["points"], 126)
        self.assertEqual(cells(self.ask({"w": table}, **ask))[0]["verdict"], "only a shared trend")

    def test_no_delay_is_marked_when_nothing_follows(self) -> None:
        result = self.ask({"w": self.weeks(3, 0.0)}, operation="correlation", metrics=summed("spend", "signups"), date_field="week", grain="week", max_delay=6)
        self.assertFalse(any(row["strongest"] for row in cells(result)))

    def test_a_delay_needs_dates_and_two_measures(self) -> None:
        table = {"w": self.weeks(1, 0.5)}
        ask = {"operation": "correlation", "metrics": summed("spend", "signups")}
        self.refused(table, "", **ask, max_delay=2)
        self.refused(table, "", **{**ask, "metrics": [*summed("spend", "signups"), {"alias": "rows", "func": "count", "field_id": "*"}]}, date_field="week", max_delay=2)
        self.refused(table, "max_delay", **ask, date_field="week", max_delay=25)


class TestAdjustedEffects(SkillCase):
    AVERAGE = {"alias": "value", "func": "avg", "field_id": "value"}

    def deals(self) -> pa.Table:
        rng = random.Random(11)
        rows = []
        for _ in range(240):
            size = rng.choice(["small", "small", "large"])
            off = rng.random() < (0.7 if size == "large" else 0.2)
            rows.append((size, off, round((60 if size == "large" else 20) - 4 * off + rng.gauss(0, 6), 2)))
        return pa.table({"size": [r[0] for r in rows], "off": [r[1] for r in rows], "value": [r[2] for r in rows]})

    def test_figures_match_statsmodels_and_turn_a_mixed_up_effect_around(self) -> None:
        table = self.deals()
        result = self.ask({"d": table}, operation="adjusted_effects", factors=["size", "off"], metric=self.AVERAGE)
        size, off = cells(result)
        self.assertEqual((size["factor"], size["level"], size["reference"]), ("size", "large", "small"))
        self.assertAlmostEqual(size["adjusted_difference"], 41.098889, places=5)
        self.assertAlmostEqual(size["lower"], 38.877986, places=5)
        self.assertAlmostEqual(off["adjusted_difference"], -5.150018, places=5)
        self.assertAlmostEqual(off["lower"], -7.284910, places=5)
        self.assertAlmostEqual(off["p_value"], 2.631147e-07, places=12)
        self.assertAlmostEqual(off["share_all_explain"], 0.8937937752991645, places=10)
        values = defaultdict(list)
        for given, value in zip(table["off"].to_pylist(), table["value"].to_pylist(), strict=True):
            values[given].append(value)
        self.assertAlmostEqual(off["plain_difference"], mean(values[True]) - mean(values[False]))
        self.assertGreater(off["plain_difference"], 0)
        self.assertTrue(any("turns around" in note for note in result.notes))

    def test_success_and_numbers_cut_into_bands(self) -> None:
        rng = random.Random(6)
        rows = [(rng.randrange(1, 101), rng.choice(["web", "store"])) for _ in range(3000)]
        won = [rng.random() < 0.2 + price / 200 for price, _ in rows]
        table = pa.table({"price": [r[0] for r in rows], "channel": [r[1] for r in rows], "won": ["yes" if w else "no" for w in won]})
        found = cells(self.ask({"d": table}, operation="adjusted_effects", factors=["price", "channel"], success=[{"field_id": "won", "op": "eq", "value": "yes"}]))
        bands = [row for row in found if row["factor"] == "price"]
        self.assertEqual(len(bands), 4)
        self.assertEqual([row["adjusted_difference"] for row in bands], sorted(row["adjusted_difference"] for row in bands))
        self.assertEqual({row["verdict"] for row in bands}, {"real difference"})
        (channel,) = (row for row in found if row["factor"] == "channel")
        self.assertEqual(channel["verdict"], "no clear difference")

    def test_factors_that_can_not_be_told_apart_are_refused(self) -> None:
        table = self.deals()
        twin = table.append_column("code", pa.array(["L" if size == "large" else "S" for size in table["size"].to_pylist()]))
        flat = table.append_column("country", pa.array(["IN"] * table.num_rows))
        dated = table.append_column("day", pa.array([date(2025, 1, 1 + n % 28) for n in range(table.num_rows)]))
        ask = {"operation": "adjusted_effects", "metric": self.AVERAGE}
        self.assertIn("follows from the other factors", self.refused({"d": twin}, "factors", **ask, factors=["size", "code"]))
        self.assertIn("same value", self.refused({"d": flat}, "factors", **ask, factors=["size", "country"]))
        self.assertIn("dates", self.refused({"d": dated}, "factors", **ask, factors=["size", "day"]))
        self.refused({"d": table}, "factors", **ask, factors=["size"])
        self.refused({"d": table}, "factors", **ask, factors=["size", "value"])
        self.refused({"d": table.append_column("channel", table["size"])}, "metric", **{**ask, "metric": {**self.AVERAGE, "field_id": "size"}}, factors=["channel", "off"])

    def test_repeat_rows_of_one_person_count_once(self) -> None:
        rng = random.Random(2)
        people = [(f"p{n}", rng.choice(["a", "b"]), rng.choice(["x", "y"]), rng.gauss(50, 10)) for n in range(60)]
        rows = [(who, plan, team, level + rng.gauss(0, 1)) for who, plan, team, level in people for _ in range(20)]
        table = pa.table({"who": [r[0] for r in rows], "plan": [r[1] for r in rows], "team": [r[2] for r in rows], "value": [r[3] for r in rows]})
        ask = {"operation": "adjusted_effects", "factors": ["plan", "team"], "metric": self.AVERAGE}
        by_row, by_person = cells(self.ask({"d": table}, **ask)), cells(self.ask({"d": table}, **ask, entity_field="who"))
        self.assertTrue(all(r["upper"] - r["lower"] < (p["upper"] - p["lower"]) / 3 for r, p in zip(by_row, by_person, strict=True)))
        mixed = table.set_column(1, "plan", pa.array([rng.choice(["a", "b"]) for _ in rows]))
        self.assertIn("several values of a factor", self.refused({"d": mixed}, "", **ask, entity_field="who"))


class TestLifetimeValue(SkillCase):
    ASK = {"operation": "lifetime_value", "entity_field": "who", "date_field": "day", "metric": SUM_AMOUNT}

    def orders(self) -> list[tuple[str, date, float]]:
        rng = random.Random(9)
        rows = []
        for n in range(400):
            first = date(2024, 1, 1) + timedelta(days=rng.randrange(365))
            rows.append((f"c{n}", first, 50.0))
            rows += [(f"c{n}", day, float(rng.randrange(5, 40))) for m in range(1, 13) if rng.random() < 0.5 and (day := first + timedelta(days=30 * m + 5)) <= date(2024, 12, 31)]
        return [*rows, ("late", date(2024, 12, 31), 10.0)]

    def table(self, rows: list[tuple[str, date, float]]) -> dict[str, pa.Table]:
        return {"t": pa.table({"who": [r[0] for r in rows], "day": [r[1] for r in rows], "amount": [r[2] for r in rows], "kind": [["a", "b"][len(r[0]) % 2] for r in rows]})}

    def test_each_age_counts_only_those_followed_that_long(self) -> None:
        rows = self.orders()
        found = cells(self.ask(self.table(rows), **self.ASK, periods=6))
        until = date(2025, 1, 1)

        def months(start: date, end: date) -> int:
            return (end.year - start.year) * 12 + end.month - start.month - (end.day < start.day)

        first: dict[str, date] = {}
        for who, day, _ in rows:
            first[who] = min(day, first.get(who, day))
        so_far = 0.0
        for age, row in enumerate(found):
            followed = {who for who, day in first.items() if months(day, until) > age}
            spent = dict.fromkeys(followed, 0.0)
            for who, day, amount in rows:
                if who in followed and months(first[who], day) == age:
                    spent[who] += amount
            so_far += mean(spent.values())
            self.assertEqual((row["periods_followed"], row["followed"], row["everyone"]), (age + 1, len(followed), len(first)))
            self.assertAlmostEqual(row["revenue_in_period"], mean(spent.values()))
            self.assertAlmostEqual(row["value_so_far"], so_far)
            if not age:
                self.assertAlmostEqual(row["upper"] - row["value_so_far"], 1.9666 * (variance(spent.values()) / len(followed)) ** 0.5, delta=0.02)

    def test_it_stops_where_too_few_have_been_followed(self) -> None:
        result = self.ask(self.table(self.orders()), **self.ASK, periods=24)
        found = cells(result)
        self.assertLess(found[-1]["periods_followed"], 12)
        self.assertGreaterEqual(found[-1]["followed"], 20)
        self.assertTrue(any("fewer than 20" in note for note in result.notes))
        self.assertTrue(any("The data starts" in note for note in result.notes))
        later = self.ask(self.table(self.orders()), **self.ASK, periods=3, starting_from="2024-03-01")
        self.assertFalse(any("The data starts" in note for note in later.notes))
        thin = self.ask(self.table(self.orders()[:30]), **self.ASK)
        self.assertEqual((thin.rows, len(thin.notes)), ((), 1))

    def test_kinds_of_customers_and_bad_arguments(self) -> None:
        tables = self.table(self.orders())
        found = cells(self.ask(tables, **self.ASK, periods=2, group_by=["kind"]))
        self.assertEqual({(row["kind"], row["periods_followed"]) for row in found}, {("a", 1), ("a", 2), ("b", 1), ("b", 2)})
        self.assertIn("starting_from", self.refused(tables, "day", **self.ASK, filters=[{"field_id": "day", "op": "gte", "value": "2024-02-01"}]))
        self.refused(tables, "group_by", **self.ASK, group_by=["kind", "who"])
        self.refused(tables, "periods", **self.ASK, periods=40)
        self.refused(tables, "grain", **self.ASK, grain="day")
        self.refused(tables, "metric", **{**self.ASK, "metric": {**SUM_AMOUNT, "func": "avg"}})


if __name__ == "__main__":
    unittest.main()
