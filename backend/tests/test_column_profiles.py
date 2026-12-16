from datetime import date
from decimal import Decimal

import pyarrow as pa

from app.application.services.profiling import profile_arrow_table


def _stats(column: pa.Array) -> tuple[int, int, int, str | None, str | None]:
    p = profile_arrow_table(pa.table({"c": column}))[0]
    return p.null_count, p.distinct_count, p.duplicate_count, p.min_value, p.max_value


def test_flat_columns_are_profiled_with_their_typed_bounds() -> None:
    assert _stats(pa.array([3, 1, None, 3])) == (1, 2, 1, "1", "3")
    assert _stats(pa.array([Decimal("5.00"), Decimal("2.50"), None], pa.decimal128(10, 2))) == (1, 2, 0, "2.50", "5.00")
    assert _stats(pa.array([date(2024, 1, 2), None, date(2023, 5, 1)])) == (1, 2, 0, "2023-05-01", "2024-01-02")
    assert _stats(pa.array([True, False, None])) == (1, 2, 0, "False", "True")
    assert _stats(pa.array([], pa.int64())) == (0, 0, 0, None, None)


def test_nan_counts_as_one_value() -> None:
    assert _stats(pa.array([1.5, float("nan"), None, float("nan"), -2.0])) == (1, 3, 1, "-2.0", "1.5")


def test_dictionary_nested_and_null_columns_are_still_profiled() -> None:
    assert _stats(pa.array(["x", "a", "x", None]).dictionary_encode()) == (1, 2, 1, "a", "x")
    assert _stats(pa.array([[1, 2], [1, 2], None, [3]])) == (1, 2, 1, "[1, 2]", "[3]")
    assert _stats(pa.array([{"a": 1}, {"a": 1}, None])) == (1, 1, 1, "{'a': 1}", "{'a': 1}")
    assert _stats(pa.array([None, None], pa.null())) == (2, 0, 0, None, None)
