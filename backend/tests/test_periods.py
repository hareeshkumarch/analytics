import unittest
from datetime import date, datetime, timedelta, timezone

from app.domain.periods import (
    RelativePeriod,
    describe_range,
    match_comparison,
    match_period,
    range_step,
    read_date_wording,
    shift_months,
    shift_range,
    unit_start,
    year_earlier,
)
from app.domain.query_dates import query_date_ranges, with_date_range
from app.domain.query_ir import parse_query_ir
from app.domain.timezone import business_date

TODAY = date(2026, 12, 22)


def day(text: str | None) -> date | None:
    return date.fromisoformat(text) if text else None


class TestCalendarSteps(unittest.TestCase):
    def test_months_shift_to_the_last_day_that_exists(self) -> None:
        self.assertEqual(shift_months(date(2026, 3, 31), -1), date(2026, 2, 28))
        self.assertEqual(shift_months(date(2028, 3, 31), -1), date(2028, 2, 29))
        self.assertEqual(shift_months(date(2028, 2, 29), -12), date(2027, 2, 28))
        self.assertEqual(shift_months(date(2026, 1, 15), -1), date(2025, 12, 15))

    def test_units_start_on_monday_and_on_the_first(self) -> None:
        self.assertEqual(unit_start(date(2026, 12, 27), "week"), date(2026, 12, 21))
        self.assertEqual(unit_start(date(2026, 12, 22), "quarter"), date(2026, 10, 1))
        self.assertEqual(unit_start(date(2026, 12, 22), "year"), date(2026, 1, 1))

    def test_ranges_read_like_a_calendar(self) -> None:
        cases = {
            ("2026-11-01", "2026-11-30"): "Nov 2026",
            ("2028-02-01", "2028-02-29"): "Feb 2028",
            ("2026-10-01", "2026-12-31"): "Q4 2026",
            ("2026-01-01", "2026-12-31"): "2026",
            ("2026-08-01", "2026-11-30"): "Aug – Nov 2026",
            ("2025-11-01", "2026-01-31"): "Nov 2025 – Jan 2026",
            ("2026-12-01", "2026-12-22"): "1–22 Dec 2026",
            ("2026-11-23", "2026-12-22"): "23 Nov – 22 Dec 2026",
            ("2025-12-22", "2026-01-05"): "22 Dec 2025 – 5 Jan 2026",
            ("2026-12-05", "2026-12-05"): "5 Dec 2026",
        }
        for (start, end), text in cases.items():
            self.assertEqual(describe_range(date.fromisoformat(start), date.fromisoformat(end)), text)


class TestEarlierRanges(unittest.TestCase):
    def assert_moved(self, moved: tuple[date, date], start: str, end: str) -> None:
        self.assertEqual(moved, (date.fromisoformat(start), date.fromisoformat(end)))

    def test_whole_months_stay_whole(self) -> None:
        self.assert_moved(shift_range(date(2026, 11, 1), date(2026, 11, 30), "month", 1, finished=True), "2026-10-01", "2026-10-31")
        self.assert_moved(shift_range(date(2028, 3, 1), date(2028, 3, 31), "month", 1, finished=True), "2028-02-01", "2028-02-29")
        self.assert_moved(shift_range(date(2026, 7, 1), date(2026, 9, 30), "quarter", 1, finished=True), "2026-04-01", "2026-06-30")

    def test_an_unfinished_period_keeps_its_number_of_days(self) -> None:
        self.assert_moved(shift_range(date(2026, 12, 1), date(2026, 12, 20), "month", 1, finished=False), "2026-11-01", "2026-11-20")
        self.assert_moved(shift_range(date(2026, 12, 1), date(2026, 12, 30), "month", 1, finished=False), "2026-11-01", "2026-11-30")
        self.assert_moved(shift_range(date(2026, 3, 1), date(2026, 3, 30), "month", 1, finished=False), "2026-02-01", "2026-02-28")
        self.assert_moved(shift_range(date(2026, 10, 1), date(2026, 12, 20), "quarter", 1, finished=False), "2026-07-01", "2026-09-20")
        self.assert_moved(shift_range(date(2026, 12, 9), date(2026, 12, 15), "day", 7, finished=False), "2026-12-02", "2026-12-08")

    def test_a_year_earlier_allows_for_leap_days_and_weekdays(self) -> None:
        self.assert_moved(year_earlier(date(2029, 2, 1), date(2029, 2, 28), "month", finished=True), "2028-02-01", "2028-02-29")
        self.assert_moved(year_earlier(date(2028, 2, 1), date(2028, 2, 29), "month", finished=False), "2027-02-01", "2027-02-28")
        start, end = year_earlier(date(2026, 12, 14), date(2026, 12, 20), "week", finished=True)
        self.assertEqual((start.weekday(), (end - start).days, (date(2026, 12, 14) - start).days), (0, 6, 364))

    def test_a_range_tells_how_often_it_repeats(self) -> None:
        cases = {
            ("2026-11-01", "2026-11-30"): ("month", 1),
            ("2026-01-01", "2026-03-15"): ("month", 3),
            ("2026-12-14", "2026-12-20"): ("week", 1),
            ("2026-12-10", "2026-12-16"): ("day", 7),
            ("2026-12-01", "2026-12-01"): ("day", 1),
        }
        for (start, end), step in cases.items():
            self.assertEqual(range_step(date.fromisoformat(start), date.fromisoformat(end)), step)

    def test_a_named_period_tells_how_often_it_repeats(self) -> None:
        cases = {
            ("this month so far", "2026-12-01", "2026-12-22"): ("month", 1),
            ("this month", "2026-12-01", "2026-12-31"): ("month", 1),
            ("last 3 months", "2026-09-01", "2026-11-30"): ("month", 3),
            ("last 3 months", "2026-10-01", "2026-12-22"): ("month", 3),
            ("last 7 days", "2026-12-16", "2026-12-22"): ("day", 7),
            ("yesterday", "2026-12-21", "2026-12-21"): ("day", 1),
            ("this year", "2026-01-01", "2026-12-22"): ("year", 1),
            ("last week", "2026-12-14", "2026-12-20"): ("week", 1),
        }
        for (asked, start, end), step in cases.items():
            with self.subTest(asked):
                found = match_period(date.fromisoformat(start), date.fromisoformat(end), TODAY, read_date_wording(asked))[0]
                self.assertEqual(found.period.step, step)
                self.assertIsNone(found.period.back("year", 1, "a year earlier").step if found.unit == "day" else None)


class TestReadingPeriods(unittest.TestCase):
    def test_dates_are_named_the_way_the_question_named_them(self) -> None:
        cases = [
            ("Net sales last month?", "2026-11-01", "2026-11-30", "last month"),
            ("Net sales this month so far", "2026-12-01", "2026-12-22", "month to date"),
            ("Net sales this month", "2026-12-01", "2026-12-31", "this month"),
            ("Sales in the last 30 days", "2026-11-23", "2026-12-22", "last 30 days"),
            ("Sales last quarter", "2026-07-01", "2026-09-30", "last quarter"),
            ("Sales last week by day", "2026-12-14", "2026-12-20", "last week"),
            ("Sales in the last three months", "2026-09-01", "2026-11-30", "last 3 months"),
            ("Trend over the last 12 months", "2025-12-22", None, "the 12 months up to today"),
            ("Revenue YTD", "2026-01-01", "2026-12-22", "year to date"),
            ("Sales yesterday", "2026-12-21", "2026-12-21", "yesterday"),
            ("Sales before this month", None, "2026-11-30", "up to the end of last month"),
        ]
        for question, start, end, label in cases:
            with self.subTest(question):
                found = match_period(day(start), day(end), TODAY, read_date_wording(question))
                self.assertEqual(found[0].period.label, label)

    def test_dates_that_fit_no_period_are_left_alone(self) -> None:
        wording = read_date_wording("Sales last month")
        for start, end in (("2026-11-02", "2026-11-30"), ("2026-03-17", "2026-12-22"), ("2025-11-01", "2025-11-30")):
            self.assertEqual(match_period(day(start), day(end), TODAY, wording), [])

    def test_wording_with_a_named_date_does_not_roll(self) -> None:
        for question in ("Sales last month", "Sales month over month", "Sales in the past 90 days", "MTD sales", "How are sales today?"):
            self.assertTrue(read_date_wording(question).rolls_forward, question)
        for question in ("Sales in November", "Sales last month vs November 2025", "Q3 sales", "Sales in May", "How may sales grow?", "Top regions by sales"):
            self.assertFalse(read_date_wording(question).rolls_forward, question)

    def test_comparisons_are_recognised(self) -> None:
        cases = [
            ("Last month vs the month before", ("2026-11-01", "2026-11-30"), ("2026-10-01", "2026-10-31"), "last month", "the month before"),
            ("Last month vs a year ago", ("2026-11-01", "2026-11-30"), ("2025-11-01", "2025-11-30"), "last month", "a year earlier"),
            ("This month vs last month", ("2026-12-01", "2026-12-22"), ("2026-11-01", "2026-11-22"), "month to date", "the month before"),
            ("This month vs last month", ("2026-12-01", "2026-12-22"), ("2026-11-01", "2026-11-30"), "month to date", "last month"),
            ("Last 30 days vs the 30 before", ("2026-11-23", "2026-12-22"), ("2026-10-24", "2026-11-22"), "last 30 days", "the 30 days before"),
            ("Yesterday vs a week ago", ("2026-12-21", "2026-12-21"), ("2026-12-14", "2026-12-14"), "yesterday", "a week earlier"),
        ]
        for question, current, previous, label, earlier in cases:
            with self.subTest(question):
                pair = match_comparison((day(current[0]), day(current[1])), (day(previous[0]), day(previous[1])), TODAY, read_date_wording(question))
                assert pair is not None
                self.assertEqual((pair[0].label, pair[1].label), (label, earlier))

    def test_every_match_rolls_forward_across_leap_days_and_year_ends(self) -> None:
        wording = read_date_wording("last month, last 30 days, last quarter, last year, last week")
        day_by_day = [date(2027, 12, 1) + timedelta(days=i) for i in range(130)]
        first = {c.period.label: RelativePeriod.from_dict(c.period.to_dict()) for t in day_by_day[:1] for c in match_period(date(2027, 11, 1), date(2027, 11, 30), t, wording)}
        last_month = first["last month"]
        for today in day_by_day:
            start, end = last_month.resolve(today)
            self.assertEqual((start.day, (end + timedelta(days=1)).day), (1, 1))
            self.assertEqual(unit_start(today, "month"), end + timedelta(days=1))
        self.assertEqual(last_month.resolve(date(2028, 3, 1)), (date(2028, 2, 1), date(2028, 2, 29)))
        self.assertEqual(last_month.back("year", 1, "").resolve(date(2028, 3, 1)), (date(2027, 2, 1), date(2027, 2, 28)))


class TestToday(unittest.TestCase):
    def test_the_business_day_follows_the_zone_through_clock_changes(self) -> None:
        late = datetime(2026, 12, 31, 19, 0, tzinfo=timezone.utc)
        self.assertEqual(business_date(late, "UTC"), date(2026, 12, 31))
        self.assertEqual(business_date(late, "Asia/Kolkata"), date(2027, 1, 1))
        self.assertEqual(business_date(datetime(2027, 1, 1, 3, 0, tzinfo=timezone.utc), "America/New_York"), date(2026, 12, 31))
        spring_forward = datetime(2027, 3, 14, 4, 30, tzinfo=timezone.utc)
        self.assertEqual(business_date(spring_forward, "America/New_York"), date(2027, 3, 13))
        self.assertEqual(business_date(spring_forward + timedelta(minutes=30), "America/New_York"), date(2027, 3, 14))


class TestQueryDates(unittest.TestCase):
    def aggregate(self, *filters: tuple[str, object], column: str = "order_date"):
        return parse_query_ir(
            {
                "operation": "aggregate", "purpose": "p", "table_id": "orders", "metrics": [{"alias": "n", "func": "count", "field_id": "*"}],
                "filters": [{"field_id": column, "op": op, "value": value} for op, value in filters],
            }
        )

    def test_bounds_are_read_and_moved_in_their_own_style(self) -> None:
        cases = [
            ((("gte", "2026-11-01"), ("lte", "2026-11-30")), ["2026-12-01", "2026-12-31"]),
            ((("gte", "2026-11-01"), ("lt", "2026-12-01")), ["2026-12-01", "2027-01-01"]),
            ((("gt", "2026-10-31"), ("lte", "2026-11-30T23:59:59")), ["2026-11-30", "2026-12-31T23:59:59"]),
            ((("gte", "2026-11-01 00:00:00"), ("lt", "2026-12-01 00:00:00")), ["2026-12-01 00:00:00", "2027-01-01 00:00:00"]),
        ]
        for filters, moved in cases:
            with self.subTest(filters):
                ir = self.aggregate(*filters)
                (found,), complete = query_date_ranges(ir, {"order_date": "date"})
                self.assertEqual((found.start, found.end, complete), (date(2026, 11, 1), date(2026, 11, 30), True))
                shifted = with_date_range(ir, type(found)(found.target, date(2026, 12, 1), date(2026, 12, 31), found.lower, found.upper))
                self.assertEqual([f.value for f in shifted.filters], moved)

    def test_a_single_day_moves_both_ways(self) -> None:
        ir = self.aggregate(("eq", "2026-12-21"))
        (found,), _ = query_date_ranges(ir, {"order_date": "date"})
        self.assertEqual((found.start, found.end), (date(2026, 12, 21), date(2026, 12, 21)))

    def test_date_filters_that_cannot_be_moved_are_reported(self) -> None:
        for filters, column in (
            ((("neq", "2026-11-01"),), "order_date"),
            ((("gte", "2026-11-01T09:30:00"),), "order_date"),
            ((("eq", 2026),), "order_year"),
            ((("eq", "November"),), "month"),
        ):
            self.assertFalse(query_date_ranges(self.aggregate(*filters, column=column), {"order_date": "date"})[1], filters)
        self.assertEqual(query_date_ranges(self.aggregate(("eq", "paid"), column="status"), {}), ([], True))


if __name__ == "__main__":
    unittest.main()
