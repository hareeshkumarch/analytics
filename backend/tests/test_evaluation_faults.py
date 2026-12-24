import tempfile
import unittest
from pathlib import Path

from app.evaluation import faults
from app.evaluation.cases import build_cases
from app.evaluation.warehouse import SEED, WarehouseShape, build_warehouse

WAREHOUSE = build_warehouse(SEED, WarehouseShape(customers=600, duplicated_customers=30, injected_notes=3, orders=8_000, events=3_000, skus=5))
CASES = tuple(case for case in build_cases(WAREHOUSE) if case.case_id in {"cohort_first_orders_feb_apr_2025", "enum_completed_revenue_2025"})
FAULTS = {fault.name: fault for fault in faults.FAULTS}


class TestFaultInjection(unittest.TestCase):
    def run_with(self, name: str | None) -> faults.FaultResult:
        with tempfile.TemporaryDirectory() as td:
            return faults.run_fault(FAULTS[name] if name else None, WAREHOUSE, CASES, Path(td), 1)

    def test_without_a_fault_cases_pass_and_misquotes_are_flagged(self) -> None:
        clean = self.run_with(None)
        self.assertEqual((clean.failed_cases, clean.unflagged_probes), ((), ()))
        self.assertFalse(clean.caught)

    def test_a_compiler_fault_fails_the_case_that_depends_on_it(self) -> None:
        found = self.run_with("cohort_bounds_ignored")
        self.assertEqual(found.failed_cases, ("cohort_first_orders_feb_apr_2025",))

    def test_a_checker_fault_lets_a_misquote_through(self) -> None:
        found = self.run_with("checker_trusts_cells")
        self.assertEqual((found.failed_cases, found.unflagged_probes), ((), ("enum_completed_revenue_2025__misread",)))

    def test_every_fault_is_listed_in_the_report(self) -> None:
        clean = faults.FaultResult("none", "", "", (), ())
        missed = faults.FaultResult("filters_dropped", "compiler", "Filters", (), ())
        markdown = faults.render_markdown((clean, missed))
        self.assertIn("**0 of 1 faults caught.**", markdown)
        self.assertIn("| filters_dropped | compiler | Filters | NOT CAUGHT |", markdown)
