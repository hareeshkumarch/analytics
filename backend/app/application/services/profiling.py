import json
import time
from collections.abc import Iterable
from datetime import datetime
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.ipc as pa_ipc

from app.domain.models import ColumnProfile, ColumnSchema, MetricDefinition, TableSchema

ISO_CURRENCIES = frozenset(
    {
        "aed", "aud", "brl", "cad", "chf", "cny", "czk", "dkk", "eur", "gbp", "hkd", "huf", "idr",
        "ils", "inr", "jpy", "krw", "mxn", "myr", "nok", "nzd", "php", "pln", "rub", "sar", "sek",
        "sgd", "thb", "try", "twd", "usd", "vnd", "zar",
    }
)
MEASURE_HINTS = ("amount", "total", "price", "cost", "revenue", "sales", "fee", "value", "balance", "spend")
NUMERIC_TYPE_HINTS = ("int", "decimal", "float", "double", "numeric", "real")
# A column whose name ends in one of these labels or identifies rows ("fee_id", "fee_type", "price_code"), so
# summing it is meaningless even when it is stored as a number.
NON_MEASURE_SUFFIXES = frozenset({"id", "key", "code", "type", "name", "status", "category"})
def _tokens(name: str) -> list[str]:
    words: list[str] = []
    current = ""
    for character in name.lower():
        if ("a" <= character <= "z") or ("0" <= character <= "9"):
            current += character
        elif current:
            words.append(current)
            current = ""
    return [*words, current] if current else words


def detect_currency(column_name: str, declared: str | None = None) -> str | None:
    if declared:
        return declared.upper()
    for token in _tokens(column_name):
        if token in ISO_CURRENCIES:
            return token.upper()
    return None


def _is_numeric(arrow_type: str) -> bool:
    lowered = arrow_type.lower()
    return any(hint in lowered for hint in NUMERIC_TYPE_HINTS)


def _is_measure(col: ColumnSchema) -> bool:
    # Only numbers can be summed. Parsers already turn numeric text ("₹1,000.50") into decimals, so a column that
    # is still text holds labels or identifiers ("FEE-001", "gateway") and SUM over it fails or means nothing.
    if not _is_numeric(col.arrow_type):
        return False
    tokens = _tokens(col.name)
    if tokens and tokens[-1] in NON_MEASURE_SUFFIXES:
        return False
    if col.currency_code:
        return True
    return any(hint in token for token in tokens for hint in MEASURE_HINTS)


def _table_label(table_name: str) -> str:
    """'order_items' -> 'Order items'."""
    words = " ".join(_tokens(table_name)) or table_name
    return f"{words[:1].upper()}{words[1:]}"


def _sum_display_name(table_name: str, column_name: str, currency: str | None) -> str:
    """'fees' + 'amount_inr' -> 'Fees total amount (INR)': no underscores, currency moved to the end."""
    words = [t for t in _tokens(column_name) if not (currency and t == currency.lower())]
    label = f"{_table_label(table_name)} total {' '.join(words) or 'amount'}"
    return f"{label} ({currency})" if currency else label


def _identifier_column(schema: TableSchema) -> str | None:
    if schema.primary_key_candidates:
        return schema.primary_key_candidates[0]
    for col in schema.columns:
        tokens = _tokens(col.name)
        if tokens and tokens[-1] == "id":
            return col.name
    return None


def _profile_key(value: object) -> object:
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))
    try:
        hash(value)
        return value
    except TypeError:
        return repr(value)


def _python_column_stats(values: list[Any]) -> tuple[int, str | None, str | None]:
    non_null = [v for v in values if v is not None]
    distinct_count = len({_profile_key(value) for value in non_null})
    try:
        min_value = str(min(non_null)) if non_null else None
        max_value = str(max(non_null)) if non_null else None
    except TypeError:
        ordered_values = sorted(str(value) for value in non_null)
        min_value = ordered_values[0] if ordered_values else None
        max_value = ordered_values[-1] if ordered_values else None
    return distinct_count, min_value, max_value


def _column_stats(column: pa.ChunkedArray) -> tuple[int, str | None, str | None]:
    try:
        bounds = pc.min_max(column)
        distinct_count = pc.count_distinct(column, mode="only_valid").as_py()
    except pa.ArrowNotImplementedError:
        return _python_column_stats(column.to_pylist())
    low, high = bounds["min"].as_py(), bounds["max"].as_py()
    return distinct_count, None if low is None else str(low), None if high is None else str(high)


def profile_arrow_table(table: pa.Table, is_sampled: bool = False) -> tuple[ColumnProfile, ...]:
    profiles: list[ColumnProfile] = []
    for col_name in table.column_names:
        column = table[col_name]
        if pa.types.is_dictionary(column.type):
            column = column.cast(column.type.value_type)
        distinct_count, min_value, max_value = _column_stats(column)
        non_null = len(column) - column.null_count
        profiles.append(
            ColumnProfile(
                column_name=col_name,
                null_count=column.null_count,
                distinct_count=distinct_count,
                duplicate_count=max(0, non_null - distinct_count),
                min_value=min_value,
                max_value=max_value,
                is_sampled=is_sampled,
            )
        )
    return tuple(profiles)


LISTED_VALUES = 20
LISTED_VALUE_CHARS = 40
FIRST_LOOK_ROWS = 10_000
FACTS_SECONDS = 2.0


def _counted(number: int, noun: str) -> str:
    return f"{number:,} {noun}" if number == 1 else f"{number:,} {noun}s"


def _listed_values(column: pa.ChunkedArray) -> str:
    """The values themselves when they are categories: few and short. One that stands in a single row is only counted."""
    if pc.count_distinct(column.slice(0, FIRST_LOOK_ROWS), mode="only_valid").as_py() > LISTED_VALUES:
        return ""
    counted = pc.value_counts(column.drop_null())
    if len(counted) > LISTED_VALUES:
        return ""
    rows = {item["values"]: item["counts"] for item in counted.to_pylist()}
    repeated = sorted(value for value, count in rows.items() if count > 1)
    if not repeated or any(len(str(value)) > LISTED_VALUE_CHARS for value in rows):
        return ""
    single = len(rows) - len(repeated)
    others = [f"plus {_counted(single, 'value')} found in one row only"] if single else []
    return ", ".join([*(json.dumps(value, ensure_ascii=False) for value in repeated), *others])


def _facts(column: pa.ChunkedArray, *, count: bool) -> list[str]:
    filled = len(column) - column.null_count
    if not filled:
        return ["empty in every row"]
    facts: list[str] = []
    if pa.types.is_date(column.type) or pa.types.is_timestamp(column.type):
        bounds = pc.min_max(column)
        first, last = (str(bounds[side].as_py())[:10] for side in ("min", "max"))
        facts.append(f"{first} to {last}" if first != last else f"always {first}")
    elif count and (pa.types.is_integer(column.type) or pa.types.is_string(column.type) or pa.types.is_large_string(column.type)):
        listed = _listed_values(column)
        if listed:
            facts.append(f"one of {listed}")
        else:
            different = pc.count_distinct(column, mode="only_valid").as_py()
            facts.append("different in every row" if different == filled else f"{different:,} different values")
    if column.null_count:
        facts.append(f"empty in {_counted(column.null_count, 'row')}")
    return facts


def copied_rows(table: pa.Table) -> int:
    if not table.num_rows:
        return 0
    return int(table.num_rows - table.group_by(table.column_names, use_threads=False).aggregate([]).num_rows)


def column_facts(table: pa.Table) -> dict[str, str]:
    """What each column holds, in words."""
    stop_counting = time.monotonic() + FACTS_SECONDS
    found: dict[str, str] = {}
    for name in table.column_names:
        column = table[name]
        if pa.types.is_dictionary(column.type):
            column = column.cast(column.type.value_type)
        found[name] = ", ".join(_facts(column, count=time.monotonic() < stop_counting))
    return found


def propose_metrics_from_schema(schema: TableSchema) -> tuple[MetricDefinition, ...]:
    proposals: list[MetricDefinition] = []
    for col in schema.columns:
        if not _is_measure(col):
            continue
        currency = detect_currency(col.name, col.currency_code)
        proposals.append(
            MetricDefinition(
                metric_id=f"{schema.table_name}__{col.name}__sum",
                display_name=_sum_display_name(schema.table_name, col.name, currency),
                expression=f"SUM({col.name})",
                grain=schema.table_name,
                unit=currency or "units",
                currency=currency,
                approved=False,
                func="sum",
                field_id=col.name,
            )
        )
    id_column = _identifier_column(schema)
    proposals.append(
        MetricDefinition(
            metric_id=f"{schema.table_name}__row_count",
            display_name=f"{_table_label(schema.table_name)} count",
            expression=f"COUNT(DISTINCT {id_column})" if id_column else "COUNT(*)",
            grain=schema.table_name,
            unit="count",
            approved=False,
            func="count_distinct" if id_column else "count",
            field_id=id_column or "*",
        )
    )
    return tuple(proposals)


def latest_date(streams: Iterable[bytes]) -> str | None:
    found = []
    for stream in streams:
        for column in pa_ipc.open_stream(pa.BufferReader(stream)).read_all().columns:
            if pa.types.is_date(column.type) or pa.types.is_timestamp(column.type):
                newest = pc.max(column).as_py()
                if newest is not None:
                    found.append(newest.date() if isinstance(newest, datetime) else newest)
    return max(found).isoformat() if found else None
