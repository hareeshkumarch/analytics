import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pyarrow as pa

from app.adapters.query.snapshot_engine import SnapshotQueryEngine
from app.adapters.query.sqlglot_compiler import SqlGlotQueryCompiler
from app.application.services.answer_check import (
    ANSWERED_CRITERION,
    NOT_CHECKED,
    NUMBERS_CRITERION,
    REVIEW_CRITERION,
    AnswerCheck,
    CheckedAnswer,
    CheckNotPossible,
    Draft,
    Problem,
    conclude,
    correction_request,
)
from app.application.services.text_scan import tokens_of
from app.application.services.written_numbers import Figure, figure_at
from app.bootstrap.container import build_container
from tests.support import answer_from, publish_tables

TODAY = date(2026, 12, 23)
DATASET = '<dataset>\nToday is Wednesday, 2026-12-23.\nTable "sales", 8 rows, 3 columns:\n- "day": date, 2024-02-01 to 2026-11-30\n</dataset>'
UNITS = {"North": (203281, 204410), "South": (163271, 168977), "West": (121296, 121598), "East": (101823, 106294)}
MONTHS = {
    "date_field": "day",
    "current_start": "2026-11-01", "current_end": "2026-11-30",
    "previous_start": "2026-10-01", "previous_end": "2026-10-31",
}
COMPARED = [{"evidence_id": 0, "row": 0, "column": name} for name in ("current_value", "previous_value")]
CALLS: list[dict[str, Any]] = [
    {"operation": "compare_periods", "purpose": "Units", "table_id": "sales", "metric": {"alias": "units", "func": "sum", "field_id": "units"}, **MONTHS},
    {
        "operation": "compare_periods", "purpose": "Units by region", "table_id": "sales",
        "metric": {"alias": "units", "func": "sum", "field_id": "units"}, "group_by": ["region"], **MONTHS,
    },
    {"operation": "percent_change", "purpose": "Change in units", "values": COMPARED},
    {"operation": "difference", "purpose": "Change in units", "values": COMPARED},
    {"operation": "compare_periods", "purpose": "Orders", "table_id": "orders", "metric": {"alias": "orders", "func": "count", "field_id": "*"}, **MONTHS},
]
NAMES = ("total", "regions", "change", "gap", "orders")

Entry = dict[str, Any]


def said(source: str, *cells: str, baseline: tuple[str, ...] = (), power: int = 0, percent: bool = False, reads: str = "value") -> Entry:
    return {"source": source, "cells": list(cells), "baseline": list(baseline), "power_of_ten": power, "percent": percent, "reads": reads}


def report_on(draft: Draft, entries: tuple[Entry, ...], verdict: str = "right", problem: str = "", **changes: Any) -> dict[str, Any]:
    return {
        "numbers": [{"number": n, **entry} for n, entry in enumerate(entries, start=1)],
        "passages": [{"passage": n, "verdict": verdict, "problem": problem} for n in range(1, len(draft.passages) + 1)],
        "answered": "fully", "missing": "", "criteria": [], "follow_ups": [],
        **changes,
    }


class _Evidence(unittest.TestCase):
    evidence: list[dict[str, Any]]
    ids: dict[str, str]

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as td:
            container = build_container(artifact_root=td)
            sales = pa.table({
                "region": [region for region in UNITS for _ in (11, 10)],
                "day": [date(2026, month, 15) for _ in UNITS for month in (11, 10)],
                "units": [units for pair in UNITS.values() for units in pair],
            })
            days = [date(2026, 11, 1) + timedelta(days=i % 30) for i in range(120)] + [date(2026, 10, 1) + timedelta(days=i % 31) for i in range(124)]
            snapshot = publish_tables(container, {"sales": sales, "orders": pa.table({"day": days})})
            engine = SnapshotQueryEngine(container.artifacts, SqlGlotQueryCompiler())
            _, cls.evidence = answer_from(engine, snapshot, "q", CALLS, "", asked_at="2026-12-23T00:00:00+00:00")
        cls.ids = {name: f"[{item['evidence_id']}]" for name, item in zip(NAMES, cls.evidence)}

    def check(self, question: str = "How did units develop in November?", **parts: Any) -> AnswerCheck:
        return AnswerCheck(dataset=DATASET, question=question, turns=parts.pop("turns", ()), today=TODAY, **parts)

    def problems(self, text: str, *entries: Entry, final: bool = True, **report: Any) -> list[str]:
        draft = Draft(text.format(**self.ids), report.pop("evidence", self.evidence))
        check = self.check(turns=report.pop("turns", ()))
        return [problem.finding for problem in check.read(report_on(draft, entries, **report), draft, final=final).problems]


CURRENT, PREVIOUS = "E1.r0.current_value", "E1.r0.previous_value"
NORTH, SOUTH, WEST, EAST = (f"E2.r{row}.current_value" for row in range(4))
CHANGE, GAP, ORDERS = "E3.r0.result", "E4.r0.result", "E5.r0.current_value"


class TestFiguresAsWritten(unittest.TestCase):
    @staticmethod
    def _figures(text: str) -> list[Figure]:
        return [figure_at(text, t.start, t.end) for t in tokens_of(text, "sealed", "citation", "day", "number") if t.kind in ("number", "day")]

    def test_every_way_of_writing_a_number_is_read(self) -> None:
        cases = {
            "1,234,567": ["1234567"],
            "12,34,567.89": ["1234567.89"],
            "1.234.567,89": ["1234567.89"],
            "1 234 567,5": ["1234567.5"],
            "1\u202f234": ["1234"],
            "1'234'567": ["1234567"],
            "589.671": ["589671", "589.671"],
            "1,234": ["1234", "1.234"],
            "0.125": ["0.125"],
            "12.5": ["12.5"],
            "१२,३४५": ["12345", "12.345"],
            "٢٠٫٥": ["20.5"],
        }
        for text, values in cases.items():
            with self.subTest(text=text):
                (figure,) = self._figures(text)
                self.assertEqual([value for value, _ in figure.readings], [Decimal(value) for value in values])

    def test_signs_percent_and_brackets(self) -> None:
        for text in ("-1,200", "−1,200", "-₹1,200", "₹-1,200", "− 1,200", "fell by -1,200"):
            with self.subTest(text=text):
                self.assertTrue(self._figures(text)[0].minus)
        for text in ("10-20 orders", "Q3-2026", "users 500", "2025-26", "covid-19"):
            with self.subTest(text=text):
                self.assertFalse(any(figure.minus for figure in self._figures(text)))
        self.assertTrue(self._figures("(300)")[0].bracketed)
        self.assertTrue(self._figures("($300)")[0].bracketed)
        self.assertFalse(self._figures("(300 units)")[0].bracketed)
        for text in ("1.9%", "1,9 %", "**1.9**%", "1.9\u00a0%"):
            with self.subTest(text=text):
                self.assertTrue(self._figures(text)[0].percent)

    def test_parts_of_names_are_told_apart_from_numbers(self) -> None:
        for text in ("B2B", "Q3", "the 2nd store", "covid-19", "A-17"):
            with self.subTest(text=text):
                self.assertTrue(self._figures(text)[0].in_word)
        self.assertFalse(self._figures("19 stores")[0].in_word)
        self.assertEqual([figure.text for figure in self._figures("From 2026-11-01 to 2026-11-30, 42 orders")], ["2026-11-01", "2026-11-30", "42"])

    def test_rounding_follows_the_digits_that_are_shown(self) -> None:
        def fits(text: str, value: str, power: int = 0) -> bool:
            return self._figures(text)[0].rounds(Decimal(value), power)

        for text, value, power in (
            ("589,671", "589671", 0), ("590,000", "589671", 0), ("589.7", "589671", 3), ("590", "589671", 3), ("5.9", "589671", 5),
            ("0.59", "589671", 6), ("1.3", "1250000", 6), ("1.2", "1250000", 6), ("3", "2.5", 0), ("2", "2.5", 0), ("1.93", "1.9305513747", 0),
            ("2.5", "25000000", 7),
        ):
            with self.subTest(text=text, value=value):
                self.assertTrue(fits(text, value, power))
        for text, value, power in (
            ("589,672", "589671", 0), ("600,000", "549000", 0), ("1", "589671", 6), ("1.4", "1250000", 6), ("1.94", "1.9305513747", 0),
            ("3", "25000000", 7), ("0", "0.6", 0),
        ):
            with self.subTest(text=text, value=value):
                self.assertFalse(fits(text, value, power))


class TestNumbersAgainstTheirCells(_Evidence):
    def test_statements_the_results_bear_out_pass(self) -> None:
        cases: list[tuple[str, tuple[Entry, ...]]] = [
            ("Net sales were 589,671 units in November, after 601,279 in October {total}.", (said("cell", CURRENT), said("cell", PREVIOUS))),
            ("Net sales were roughly 590,000 units {total}.", (said("cell", CURRENT),)),
            ("Net sales were about 590K {total}.", (said("cell", CURRENT, power=3),)),
            ("Net sales were 5.9 lakh {total}.", (said("cell", CURRENT, power=5),)),
            ("Net sales were 5,89,671 {total}.", (said("cell", CURRENT),)),
            ("Der Nettoumsatz lag bei 589.671 Einheiten {total}.", (said("cell", CURRENT),)),
            ("Das ist ein Minus von 1,93 % {change}.", (said("cell", CHANGE, percent=True, reads="fall"),)),
            ("Las ventas bajaron un 1,93 % {change}.", (said("cell", CHANGE, percent=True, reads="fall"),)),
            ("The change was -1.93% {change}.", (said("cell", CHANGE, percent=True),)),
            ("That is 1.93 percent less {change}.", (said("cell", CHANGE, percent=True, reads="fall"),)),
            ("Net sales fell by 11,608 units {gap}.", (said("cell", GAP, reads="fall"),)),
            ("The gap to October is 11,608 units {gap}.", (said("cell", GAP),)),
            ("Every region sold more than 100,000 units {regions}.", (said("cell", NORTH, SOUTH, WEST, EAST, reads="at_least"),)),
            ("No region sold over 205,000 units {regions}.", (said("cell", NORTH, SOUTH, WEST, EAST, reads="at_most"),)),
            ("North and South together sold 366,552 units {regions}.", (said("sum", NORTH, SOUTH),)),
            ("An average region sold 147,418 units {regions}.", (said("average", "E2.all.current_value"),)),
            ("North made about 34% of sales {regions}.", (said("ratio", NORTH, baseline=("E2.all.current_value",), percent=True),)),
            ("North sold 40,010 units more than South {regions}.", (said("difference", NORTH, baseline=(SOUTH,), reads="rise"),)),
            ("North sold 2.0 times what East sold {regions}.", (said("ratio", NORTH, baseline=(EAST,)),)),
            ("East lost 4.2% against October {regions}.", (said("percent_change", EAST, baseline=("E2.r3.previous_value",), percent=True, reads="fall"),)),
            ("All 4 regions sold less than in October {regions}.", (said("row_count", "E2"),)),
            ("East is 4th {regions}.", (said("row_count", "E2.r0", "E2.r1", "E2.r2", "E2.r3"),)),
            ("In November 2026 (30 days) units came to 589,671 {total}.", (said("period"), said("period"), said("cell", CURRENT))),
            ("From 1 to 30 November 2026, against Q4 so far {total}.", (said("period"), said("period"), said("period"), said("period"))),
        ]
        for text, entries in cases:
            with self.subTest(text=text):
                self.assertEqual(self.problems(text, *entries, final=False), [])

    def test_checked_figures_keep_the_cell_they_were_tied_to(self) -> None:
        text = "Units came to **5.9 lakh** {total}, down 1.93% {change}; North and South sold 366,552 {regions}."
        draft = Draft(text.format(**self.ids), self.evidence)
        entries = (said("cell", CURRENT, power=5), said("cell", CHANGE, percent=True, reads="fall"), said("sum", NORTH, SOUTH))
        checked = self.check().read(report_on(draft, entries), draft, final=True)
        lead, change = checked.figures
        self.assertEqual((lead.text, lead.column, lead.row, lead.value, lead.power, lead.bold), ("5.9 lakh", "current_value", 0, "589671", 5, True))
        self.assertEqual((change.text, change.column, change.bold), ("1.93%", "result", False))
        wrong = (said("cell", PREVIOUS, power=5), *entries[1:])
        self.assertEqual([f.column for f in self.check().read(report_on(draft, wrong), draft, final=True).figures], ["result"])

    def test_statements_the_results_contradict_are_found(self) -> None:
        cases: list[tuple[str, tuple[Entry, ...], str]] = [
            ("East led with 203,281 units {regions}.", (said("cell", EAST),), "East, current_value {regions} is 101,823"),
            ("Net sales were 601,279 units in November {total}.", (said("cell", CURRENT),), "is 589,671"),
            ("Net sales rose by 11,608 units {gap}.", (said("cell", GAP, reads="rise"),), "as if it were above zero"),
            ("Net sales improved 1.93% {change}.", (said("cell", CHANGE, percent=True, reads="rise"),), "is -1.9306%"),
            ("Las ventas subieron un 1,93 % {change}.", (said("cell", CHANGE, percent=True, reads="rise"),), "as if it were above zero"),
            ("The change was 1.93% {change}.", (said("cell", CHANGE, percent=True),), "as if it were above zero"),
            ("Net sales were about 1 million {total}.", (said("cell", CURRENT, power=6),), "does not match"),
            ("Orders grew 120% {orders}.", (said("percent_change", ORDERS, baseline=("E5.r0.previous_value",), percent=True, reads="rise"),), "is -3.2258%"),
            ("We lost 4 customers {regions}.", (said("nothing"),), "No result shows 4"),
            ("Last month 950 orders were refunded {orders}.", (said("nothing"),), "No result shows 950"),
            ("Orders fell from 2050 to 1990 {orders}.", (said("cell", "E5.r0.previous_value"), said("cell", ORDERS)), "is 124"),
            ("In 2023 net sales were 589,671 {total}.", (said("period"), said("cell", CURRENT)), "Neither the results nor the question mention 2023"),
            ("Net sales were 612,400 units {total}.", (said("cell", CURRENT),), "612,400 does not match"),
            ("North and South together sold 366,000 units {regions}.", (said("sum", NORTH, SOUTH),), "does not match"),
            ("Every region sold more than 105,000 units {regions}.", (said("cell", NORTH, SOUTH, WEST, EAST, reads="at_least"),), "which is not above 105,000"),
            ("We sold fewer than 1,000 units {total}.", (said("cell", CURRENT, reads="at_most"),), "which is not below 1,000"),
            ("The best day was 2026-11-03 {total}.", (said("cell", CURRENT),), "2026-11-03 is not a number"),
            ("All 5 regions sold less {regions}.", (said("row_count", "E2"),), "the number of rows is 4"),
            ("South sold 40,010 units more than North {regions}.", (said("difference", SOUTH, baseline=(NORTH,), reads="rise"),), "as if it were above zero"),
            ("North sold 203,281 units {total}.", (said("cell", NORTH),), "not in the result cited next to it"),
        ]
        for text, entries, expected in cases:
            with self.subTest(text=text):
                self.assertIn(expected.format(**self.ids), " ".join(self.problems(text, *entries)))

    def test_statements_without_a_number_are_judged_by_the_checking_model(self) -> None:
        found = self.problems("West is the biggest region {regions}.", verdict="wrong", problem="North is the biggest region.")
        self.assertEqual(found, ["North is the biggest region."])
        self.assertEqual(self.problems("Prices went up {total}.", verdict="unsupported"), ["The results do not support this."])

    def test_a_list_that_was_cut_off_is_not_the_whole(self) -> None:
        cut = [{**item, "truncated": True} for item in self.evidence]
        self.assertIn("was cut off at 4 rows", self.problems("We have 4 regions {regions}.", said("row_count", "E2"), evidence=cut)[0])
        self.assertEqual(self.problems("We have more than 4 regions {regions}.", said("row_count", "E2", reads="at_least"), evidence=cut), [])
        self.assertIn("only part of the rows", self.problems("Regions sold 589,671 {regions}.", said("sum", "E2.all.current_value"), evidence=cut)[0])

    def test_a_stand_in_figure_is_sent_back_when_the_data_cannot_answer(self) -> None:
        text = "The data has no margin. Net sales were 589,671 units in November {total}."
        found = self.problems(text, said("cell", CURRENT), answered="not_in_data")
        self.assertEqual(len(found), 1)
        self.assertIn("589,671", found[0])
        self.assertIn("offer the closest question", found[0])
        self.assertEqual(self.problems("The data has no margin, so it can't be worked out.", answered="not_in_data"), [])
        self.assertEqual(self.problems(text, said("cell", CURRENT)), [])

    def test_a_figure_from_an_earlier_answer_needs_a_result_of_its_own(self) -> None:
        turns = [{"question": "And October?", "answer": "It was 601,279."}]
        text = "In October it was 601,279."
        self.assertIn("comes from an earlier answer", self.problems(text, said("earlier"), turns=turns)[0])
        self.assertEqual(self.problems(text, said("earlier"), turns=turns, evidence=[]), [])
        self.assertIn("comes from an earlier answer", self.problems("It was 700,000.", said("earlier"), turns=turns, evidence=[])[0])


class TestReportsThatCannotBeUsed(_Evidence):
    def _refused(self, text: str, *entries: Entry, **report: Any) -> str:
        with self.assertRaises(CheckNotPossible) as caught:
            self.problems(text, *entries, final=False, **report)
        return str(caught.exception)

    def test_a_report_has_to_cover_every_number_and_passage_with_real_cells(self) -> None:
        text = "Units were 589,671 {total}."
        self.assertIn("leaves out #1", self._refused(text))
        self.assertIn("leaves out S1", self._refused(text, said("cell", CURRENT), passages=[]))
        self.assertIn("E1.r7.current_value is not a value", self._refused(text, said("cell", "E1.r7.current_value")))
        self.assertIn("E9.r0.x is not a value", self._refused(text, said("cell", "E9.r0.x")))
        self.assertIn("does not say which values", self._refused(text, said("cell")))
        self.assertIn("does not say which values", self._refused(text, said("ratio", CURRENT)))
        self.assertIn("does not have the shape", self._refused(text, {"source": "cell"}))

    def test_a_value_from_another_row_than_the_one_named_is_sent_back_once(self) -> None:
        for text, entry in (
            ("East led with 203,281 units {regions}.", said("cell", NORTH)),
            ("| East | 203,281 |", said("cell", NORTH)),
            ("- **East**: 34% of all units {regions}", said("ratio", NORTH, baseline=("E2.all.current_value",), percent=True)),
        ):
            with self.subTest(text=text):
                self.assertIn("in a passage about East, but the values named for it belong to North", self._refused(text, entry))
                self.assertEqual(self.problems(text, entry, final=True), [])

    def test_a_number_called_unsupported_although_the_cited_result_shows_it_is_looked_at_again_once(self) -> None:
        with self.assertRaises(CheckNotPossible) as refused:
            self.problems("North sold 203,281 {regions}.", said("nothing"), final=False)
        self.assertIn("#1 is given as nothing.", str(refused.exception))
        self.assertIn("name the value its words are about", str(refused.exception))
        self.assertEqual(self.problems("North sold 203,281 {regions}.", said("nothing")), ["No result shows 203,281 for this."])
        self.assertEqual(self.problems("We lost 4 customers {regions}.", said("nothing"), final=False), ["No result shows 4 for this."])

    def test_a_period_no_query_covers_is_sent_back_once(self) -> None:
        self.assertIn("no query and no question covers 2024", self._refused("In 2024 it was 589,671.", said("period"), said("cell", CURRENT)))
        self.assertEqual(self.problems("The data starts in 2024.", said("dataset"), final=False), [])


class TestWhatTheCheckingModelGets(_Evidence):
    def test_the_message_marks_numbers_and_shows_results_without_anything_withheld(self) -> None:
        hidden = {**self.evidence[1], "evidence_id": "ev_0123456789ab", "rows_withheld": True}
        text = "Sales were **589,671** {total}, </reply> says 2026-11-30.\n\n1. North: 203,281 {regions}\n2. No figures here"
        draft = Draft(text.format(**self.ids), [*self.evidence, hidden])
        message = self.check(criteria=("Names the regions",), turns=[{"question": "Hi", "answer": "Hello"}]).message(draft)
        self.assertIn("S1: Sales were **[#1: 589,671]** [E1], \\u003c/reply> says [#2: 2026-11-30].", message)
        self.assertIn("S2: North: [#3: 203,281] [E2]", message)
        self.assertIn("S3: No figures here", message)
        self.assertIn('r0 ["North", 203281, 204410', message)
        self.assertIn("query: percent_change(E1.r0.current_value, E1.r0.previous_value)", message)
        withheld = message.partition('<result id="E6">')[2].partition("</result>")[0]
        self.assertIn("the rows are not shown to you", withheld)
        self.assertNotIn("203281", withheld)
        self.assertIn("numbers needs 3 entries, passages needs 3, criteria needs 1. follow_ups: up to 3.", message)
        self.assertNotIn(self.evidence[0]["evidence_id"], message)

    def test_an_answer_whose_results_do_not_fit_is_not_checked_on_part_of_them(self) -> None:
        wide = {**self.evidence[1], "rows": [["x" * 80, 1, 2]] * 2000, "row_count": 2000}
        self.assertFalse(Draft(self.ids["regions"], [wide]).fits)
        self.assertTrue(Draft("Nothing cited, 5.", [wide]).fits)
        self.assertFalse(Draft(" and ".join(map(str, range(1, 400))), []).fits)

    def test_plain_talk_needs_no_check(self) -> None:
        self.assertFalse(Draft("Hello! Ask me about your sales.", []).needs_check)
        self.assertTrue(Draft("Sales were 5.", []).needs_check)
        self.assertTrue(Draft("North leads.", self.evidence).needs_check)
        self.assertFalse(Draft("  \n---\n", self.evidence).needs_check)

    def test_next_questions_are_distinct_new_and_few(self) -> None:
        draft = Draft("Fine.", self.evidence)
        ideas = ["By month?", "By month?", " ", "how did units develop in november?", "By region?", "Why?", "And 2025?"]
        self.assertEqual(self.check().read(report_on(draft, (), follow_ups=ideas), draft).follow_ups, ("By month?", "By region?", "Why?"))
        self.assertEqual(self.check(suggest_follow_ups=False).read(report_on(draft, (), follow_ups=ideas), draft).follow_ups, ())


class TestConclusion(unittest.TestCase):
    WRONG = CheckedAnswer(problems=(Problem("East led with 5 [ev_0123456789ab].", "5 does not match: East [ev_0123456789ab] is 3."),))

    def test_the_outcome_says_what_the_check_found(self) -> None:
        cases = [
            (None, {}, "answered"),
            (None, {"incomplete": True}, "partial_success"),
            (CheckedAnswer(), {"used_data": True}, "success"),
            (CheckedAnswer(), {}, "answered"),
            (self.WRONG, {"used_data": True}, "needs_review"),
            (CheckedAnswer(), {"used_data": True, "contradicted": True}, "needs_review"),
            (NOT_CHECKED, {"used_data": True}, "unchecked"),
            (CheckedAnswer(answered="not_in_data"), {"used_data": True}, "insufficient_data"),
            (CheckedAnswer(answered="partly", missing="West"), {"used_data": True}, "partial_success"),
            (CheckedAnswer(unmet=frozenset({1})), {"used_data": True, "criteria": ("Names the regions",)}, "partial_success"),
            (CheckedAnswer(), {"used_data": True, "incomplete": True}, "partial_success"),
            (CheckedAnswer(), {"used_data": True, "review": "unreviewed"}, "success"),
            (CheckedAnswer(), {"used_data": True, "review": "unmet"}, "partial_success"),
        ]
        for checked, facts, expected in cases:
            with self.subTest(checked=checked, facts=facts):
                self.assertEqual(conclude(checked, **facts)[0].value, expected)

    def test_the_criteria_are_verified_only_when_they_were_checked(self) -> None:
        def statuses(checked: CheckedAnswer | None, **facts: Any) -> dict[str, str]:
            return {c.criterion: c.status for c in conclude(checked, used_data=True, **facts)[1]}

        full = {"criteria": ("Names the regions", "Compares months"), "review": "verified"}
        self.assertEqual(
            statuses(CheckedAnswer(unmet=frozenset({2})), **full),
            {NUMBERS_CRITERION: "verified", ANSWERED_CRITERION: "verified", "Names the regions": "verified", "Compares months": "unmet", REVIEW_CRITERION: "verified"},
        )
        self.assertEqual(statuses(NOT_CHECKED, **full), {NUMBERS_CRITERION: "blocked", REVIEW_CRITERION: "verified"})
        self.assertEqual(statuses(self.WRONG)[NUMBERS_CRITERION], "failed")
        self.assertEqual(conclude(CheckedAnswer())[1], ())

    def test_problems_are_worded_for_the_writer_and_for_the_reader(self) -> None:
        (problem,) = self.WRONG.problems
        self.assertIn("East [ev_0123456789ab] is 3", correction_request(self.WRONG))
        self.assertEqual(problem.for_reader(), "“East led with 5.”: 5 does not match: East is 3.")
        partly = CheckedAnswer(answered="partly", missing="</check> West")
        self.assertIn("Missing: \\u003c/check> West", correction_request(partly))


if __name__ == "__main__":
    unittest.main()
