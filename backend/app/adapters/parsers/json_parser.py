import json
from typing import Any

import pyarrow as pa

from app.adapters.parsers.inference import infer_column, with_clean_names
from app.adapters.parsers.registry import ParsedTable, serialize_arrow_ipc_checked
from app.domain.errors import LimitExceededError, ValidationError
from app.domain.limits import DataLimits
from app.domain.models import ColumnSchema

_INT64 = (-(2**63), 2**63 - 1)
MIXED_TYPES_NOTE = "Values in this field have different JSON types (for example numbers and text), so it was kept as text."
LARGE_INTEGER_NOTE = "Some whole numbers are too large for a 64-bit integer, so this column was kept as text."


def _json_kind(value: Any) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    return "text"


def _as_text(value: Any) -> str | None:
    if value is None or isinstance(value, str):
        return value
    return json.dumps(value, separators=(",", ":"))


def _column(name: str, values: list[Any]) -> tuple[pa.Array, ColumnSchema]:
    kinds = {_json_kind(v) for v in values if v is not None}
    if kinds == {"bool"}:
        return pa.array(values, type=pa.bool_()), ColumnSchema(name=name, arrow_type="bool")
    if kinds and kinds <= {"int", "float"}:
        if "float" in kinds:
            return pa.array(values, type=pa.float64()), ColumnSchema(name=name, arrow_type="double")
        if all(_INT64[0] <= v <= _INT64[1] for v in values if v is not None):
            return pa.array(values, type=pa.int64()), ColumnSchema(name=name, arrow_type="int64")
        texts = [_as_text(v) for v in values]
        return pa.array(texts, type=pa.string()), ColumnSchema(name=name, arrow_type="string", note=LARGE_INTEGER_NOTE)
    if kinds == {"text"} or not kinds:
        return infer_column(name, [_as_text(v) for v in values])
    texts = [_as_text(v) for v in values]
    return pa.array(texts, type=pa.string()), ColumnSchema(name=name, arrow_type="string", note=MIXED_TYPES_NOTE)


def _table(columns: dict[str, list[Any]]) -> tuple[pa.Table, tuple[ColumnSchema, ...]]:
    built = [_column(name, values) for name, values in columns.items()]
    table = pa.Table.from_arrays([array for array, _ in built], names=[schema.name for _, schema in built])
    return with_clean_names(table, [schema for _, schema in built])


def _loads(text: str, where: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValidationError(f"{where} is not valid JSON: {exc.msg} at line {exc.lineno}, column {exc.colno}") from exc
    except RecursionError as exc:
        raise ValidationError(f"{where} is nested too deeply to read") from exc


def _ndjson_records(text: str) -> list[dict[str, Any]]:
    records = []
    for idx, line in enumerate(text.splitlines()):
        line = line.strip()
        if not line:
            continue
        obj = _loads(line, f"NDJSON line {idx + 1}")
        if not isinstance(obj, dict):
            raise ValidationError(f"NDJSON line {idx + 1} must be a JSON object")
        records.append(obj)
    return records


def _first_line_is_a_document(text: str) -> bool:
    try:
        return isinstance(json.loads(text.split("\n", 1)[0]), dict)
    except (json.JSONDecodeError, RecursionError):
        return False


class JsonFileParser:
    format_name = "json"

    def parse(
        self,
        raw_bytes: bytes,
        table_name: str,
        limits: DataLimits,
        options: dict[str, Any] | None = None,
    ) -> list[ParsedTable]:
        if len(raw_bytes) > limits.max_uploaded_file_bytes:
            raise LimitExceededError(
                f"Uploaded JSON exceeds max_uploaded_file_bytes ({len(raw_bytes)} > {limits.max_uploaded_file_bytes})"
            )
        opts = options or {}
        array_mappings: dict[str, str] = opts.get("array_mappings", {})

        try:
            text = raw_bytes.decode("utf-8-sig").strip()
        except UnicodeDecodeError as exc:
            raise ValidationError(
                f"JSON must be UTF-8 text, but byte {exc.start} is not valid UTF-8",
                remediation="Save the file as UTF-8 and upload it again.",
            ) from exc
        if not text:
            raise ValidationError("JSON file is empty")

        records: list[dict[str, Any]]
        if opts.get("ndjson"):
            records = _ndjson_records(text)
        else:
            try:
                parsed = _loads(text, "The file")
            except ValidationError:
                if "\n" not in text or not _first_line_is_a_document(text):
                    raise
                parsed = _ndjson_records(text)
            if isinstance(parsed, dict):
                collection_path = opts.get("collection_path")
                if collection_path:
                    cur: Any = parsed
                    for part in collection_path.split("."):
                        if not isinstance(cur, dict) or part not in cur:
                            raise ValidationError(f"Collection path {collection_path!r} not found")
                        cur = cur[part]
                    parsed = cur
                else:
                    parsed = [parsed]
            if not isinstance(parsed, list) or not all(isinstance(r, dict) for r in parsed):
                raise ValidationError("JSON root or collection_path must resolve to a list of objects")
            records = parsed

        if not records:
            raise ValidationError("JSON contains zero records")
        if len(records) > limits.max_rows_per_dataset:
            raise LimitExceededError(f"JSON exceeds max_rows_per_dataset ({len(records)})")

        all_keys: list[str] = []
        seen_keys: set[str] = set()
        nested_array_fields: set[str] = set()
        for rec in records:
            for k, v in rec.items():
                if k not in seen_keys:
                    seen_keys.add(k)
                    all_keys.append(k)
                if isinstance(v, list):
                    nested_array_fields.add(k)

        unmapped = [f for f in sorted(nested_array_fields) if f not in array_mappings]
        if unmapped:
            raise ValidationError(
                f"Nested JSON array fields require explicit child-table mapping or exclusion: {', '.join(unmapped)}",
                field_errors={f: "Specify 'child_table' or 'exclude' in array_mappings" for f in unmapped},
                remediation="Map each nested array to a child table or explicitly exclude it.",
            )

        scalar_keys = [k for k in all_keys if k not in nested_array_fields]
        if len(scalar_keys) > limits.max_columns_per_dataset:
            raise LimitExceededError(f"JSON exceeds max_columns_per_dataset ({len(scalar_keys)})")

        columns_data: dict[str, list[Any]] = {k: [] for k in scalar_keys}
        for rec in records:
            for k in scalar_keys:
                val = rec.get(k)
                if isinstance(val, dict):
                    val = json.dumps(val, separators=(",", ":"))
                if val is not None and len(str(val)) > limits.max_chars_per_cell:
                    raise LimitExceededError(f"JSON cell in field {k!r} exceeds max_chars_per_cell")
                columns_data[k].append(val)

        main_table, col_schemas = _table(columns_data)
        main_ipc = serialize_arrow_ipc_checked(main_table, limits)
        results = [
            ParsedTable(
                table_name=table_name,
                arrow_table=main_table,
                columns=col_schemas,
                ipc_bytes=main_ipc,
            )
        ]

        cumulative_bytes = len(main_ipc)
        for arr_field, mode in array_mappings.items():
            if mode == "exclude":
                continue
            if mode != "child_table":
                raise ValidationError(f"Invalid array_mappings mode {mode!r} for {arr_field!r}")
            child_rows: list[dict[str, Any]] = []
            for idx, rec in enumerate(records):
                items = rec.get(arr_field) or []
                for item_idx, item in enumerate(items):
                    if isinstance(item, dict):
                        row: dict[str, Any] = {"_parent_row_index": idx, "_item_index": item_idx}
                        for ck, cv in item.items():
                            row[ck] = json.dumps(cv) if isinstance(cv, (dict, list)) else cv
                        child_rows.append(row)
                    else:
                        child_rows.append({"_parent_row_index": idx, "_item_index": item_idx, "value": item})
            if child_rows:
                child_keys = list(dict.fromkeys(k for r in child_rows for k in r.keys()))
                child_table, child_schemas = _table({k: [r.get(k) for r in child_rows] for k in child_keys})
                child_ipc = serialize_arrow_ipc_checked(child_table, limits, cumulative_bytes)
                cumulative_bytes += len(child_ipc)
                results.append(
                    ParsedTable(
                        table_name=f"{table_name}__{arr_field}",
                        arrow_table=child_table,
                        columns=child_schemas,
                        ipc_bytes=child_ipc,
                    )
                )

        return results
