"""The vectorised import path must give exactly what the per-cell rules give, and only take the shapes it can."""

import pytest

from app.adapters.parsers.inference import _infer_clean_column, _infer_column_exact, infer_column

SAME_RESULT = [
    ["1", "2", "", None, " 3 "],
    ["-5", "10", "0", "-0"],
    ["1.5", "2.25", "-0.50", ""],
    ["1.123", "2"],
    ["10", "20.5"],
    ["\t7\t", "8"],
    ["2026-10-01", "2026-02-28", ""],
    ["9" * 25, "12"],
    ["0." + "1" * 20, "1"],
    ["1" * 37 + ".5"],
    ["00123", "456"],
    ["0.5", "0"],
    ["2026-02-30", "2026-01-01"],
    ["2026-10-01", "2026-10-01 10:00"],
    ["₹1,000.50", "200"],
    ["1,234", "5"],
    ["(5)", "3"],
    ["abc", "1"],
    ["", None, "  "],
    ["1e5", "2"],
    ["1.", "2"],
    ["+5", "6"],
    ["٢٠٢٦", "3"],
    ["1.500", "12.000"],
    ["1.500", "0.750"],
    ["012.500", "3"],
    ["0.125", "00.500"],
    ["5\r", "6"],
]


@pytest.mark.parametrize("values", SAME_RESULT, ids=[repr(v)[:40] for v in SAME_RESULT])
def test_fast_path_matches_the_exact_rules(values: list[str | None]) -> None:
    array, schema = infer_column("c", values)
    exact_array, exact_schema = _infer_column_exact("c", values)
    assert array.type == exact_array.type
    assert array.to_pylist() == exact_array.to_pylist()
    assert schema == exact_schema


@pytest.mark.parametrize(
    "values, arrow_type",
    [
        (["1", "2", ""], "int64"),
        (["1.5", "-2"], "decimal128(38,2)"),
        (["0.125"], "decimal128(38,3)"),
        (["2026-10-31", None], "date32[day]"),
    ],
)
def test_clean_columns_take_the_fast_path(values: list[str | None], arrow_type: str) -> None:
    fast = _infer_clean_column("c", values)
    assert fast is not None and fast[1].arrow_type == arrow_type


@pytest.mark.parametrize(
    "values",
    [["00123", "4"], ["₹5", "6"], ["1,234"], ["(5)"], ["03/04/2026"], ["2026-10-31 10:00"], ["9" * 25], ["2026-02-30"], ["x"], ["", None], ["1.500", "2"]],
)
def test_anything_else_is_left_to_the_exact_rules(values: list[str | None]) -> None:
    assert _infer_clean_column("c", values) is None
