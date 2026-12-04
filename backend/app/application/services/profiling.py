import json
import re

import pyarrow as pa
import pyarrow.compute as pc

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
_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(name: str) -> list[str]:
    return _TOKEN.findall(name.lower())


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


def _profile_values(column: pa.ChunkedArray) -> tuple[int, int, str | None, str | None]:
    """Null count, distinct count and range, value by value: for nested values Arrow can't compare."""
    values = column.to_pylist()
    non_null = [v for v in values if v is not None]
    distinct_count = len({_profile_key(value) for value in non_null})
    try:
        min_value = str(min(non_null)) if non_null else None
        max_value = str(max(non_null)) if non_null else None
    except TypeError:
        ordered_values = sorted(str(value) for value in non_null)
        min_value = ordered_values[0] if ordered_values else None
        max_value = ordered_values[-1] if ordered_values else None
    return len(values) - len(non_null), distinct_count, min_value, max_value


def _profile_arrow(column: pa.ChunkedArray) -> tuple[int, int, str | None, str | None]:
    """The same figures computed inside Arrow, without turning every value into a Python object."""
    distinct_count = int(pc.count_distinct(column, mode="only_valid").as_py())
    extremes = pc.min_max(column)
    low, high = extremes["min"].as_py(), extremes["max"].as_py()
    return column.null_count, distinct_count, None if low is None else str(low), None if high is None else str(high)


def profile_arrow_table(table: pa.Table, is_sampled: bool = False) -> tuple[ColumnProfile, ...]:
    profiles: list[ColumnProfile] = []
    for col_name in table.column_names:
        column = table[col_name]
        plain = not (pa.types.is_nested(column.type) or pa.types.is_dictionary(column.type) or pa.types.is_null(column.type))
        try:
            null_count, distinct_count, min_value, max_value = (
                _profile_arrow(column) if plain else _profile_values(column)
            )
        except (pa.ArrowNotImplementedError, pa.ArrowInvalid, pa.ArrowTypeError):
            null_count, distinct_count, min_value, max_value = _profile_values(column)
        profiles.append(
            ColumnProfile(
                column_name=col_name,
                null_count=null_count,
                distinct_count=distinct_count,
                duplicate_count=max(0, len(column) - null_count - distinct_count),
                min_value=min_value,
                max_value=max_value,
                is_sampled=is_sampled,
            )
        )
    return tuple(profiles)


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
