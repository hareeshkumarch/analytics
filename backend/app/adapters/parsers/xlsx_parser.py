import io
import zipfile
from typing import Any

import openpyxl
from openpyxl.utils.cell import range_boundaries
from openpyxl.xml.constants import SHEET_MAIN_NS
from openpyxl.xml.functions import iterparse

from app.adapters.parsers.inference import Cell, clean_column_names, clean_label, infer_typed_table
from app.adapters.parsers.registry import ParsedTable, serialize_arrow_ipc_checked
from app.domain.errors import LimitExceededError, SecurityPolicyError, ValidationError
from app.domain.limits import DataLimits

PRINTER_SETTINGS_PREFIX = "xl/printersettings/printersettings"
PRINTER_SETTINGS_SUFFIX = ".bin"


def _printer_settings(name: str) -> bool:
    number = name.removeprefix(PRINTER_SETTINGS_PREFIX).removesuffix(PRINTER_SETTINGS_SUFFIX)
    return name.startswith(PRINTER_SETTINGS_PREFIX) and name.endswith(PRINTER_SETTINGS_SUFFIX) and number.isdecimal()
_EMBEDDED_OBJECT_DIRS = ("xl/activex/", "xl/embeddings/")
SHEET_NAME_CHARS = 64


def _reject_unsafe_part(lower_name: str) -> None:
    if "vbaproject" in lower_name or lower_name.startswith("xl/macrosheets/"):
        raise SecurityPolicyError("Macro-enabled workbooks (.xlsm/vbaProject.bin) are rejected")
    if "externallinks" in lower_name:
        raise SecurityPolicyError("Workbooks with external links are rejected")
    is_binary = lower_name.endswith(".bin") and not _printer_settings(lower_name)
    if is_binary or lower_name.startswith(_EMBEDDED_OBJECT_DIRS):
        raise SecurityPolicyError("Workbooks with embedded binary, ActiveX or OLE objects are rejected")


def _validate_xlsx_zip_safety(raw_bytes: bytes, limits: DataLimits) -> None:
    if len(raw_bytes) > limits.max_uploaded_file_bytes:
        raise LimitExceededError(
            f"Uploaded XLSX exceeds max_uploaded_file_bytes ({len(raw_bytes)} > {limits.max_uploaded_file_bytes})"
        )
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            total_uncompressed = 0
            for info in zf.infolist():
                _reject_unsafe_part(info.filename.lower())
                total_uncompressed += info.file_size
                if total_uncompressed > limits.max_expanded_xlsx_bytes:
                    raise LimitExceededError(
                        f"Expanded XLSX size exceeds max_expanded_xlsx_bytes ({limits.max_expanded_xlsx_bytes})"
                    )
    except zipfile.BadZipFile as exc:
        raise ValidationError("Invalid or encrypted XLSX archive") from exc


MERGE_CELL_TAG = f"{{{SHEET_MAIN_NS}}}mergeCell"


class MergedCells:
    def __init__(self, archive: zipfile.ZipFile, path: str) -> None:
        self._spans: dict[tuple[int, int], tuple[int, int]] = {}
        self._values: dict[tuple[int, int], Any] = {}
        if path in archive.namelist():
            with archive.open(path) as sheet:
                for _, element in iterparse(sheet):
                    if element.tag == MERGE_CELL_TAG:
                        self._add(element.get("ref", ""))
                    element.clear()
        self._starts = set(self._spans.values())
        self._widths: dict[int, int] = {}
        for row, col in self._spans:
            self._widths[row] = max(self._widths.get(row, 0), col)

    def _add(self, ref: str) -> None:
        first_col, first_row, last_col, last_row = range_boundaries(ref)
        for row in range(first_row, last_row + 1):
            for col in range(first_col, last_col + 1):
                if (row, col) != (first_row, first_col):
                    self._spans[(row, col)] = (first_row, first_col)

    def fill(self, row_number: int, row: tuple[Any, ...]) -> tuple[Any, ...]:
        if not self._spans:
            return row
        cells = [*row, *[None] * (self._widths.get(row_number, 0) - len(row))]
        for index, value in enumerate(cells):
            place = (row_number, index + 1)
            if place in self._starts:
                self._values[place] = value
            elif value is None and place in self._spans:
                cells[index] = self._values.get(self._spans[place])
        return tuple(cells)


def _content_width(values: tuple[Any, ...] | list[Any]) -> int:
    filled = [i for i, v in enumerate(values) if v is not None and not (isinstance(v, str) and not v.strip())]
    return filled[-1] + 1 if filled else 0


class XlsxFileParser:
    format_name = "xlsx"

    def parse(
        self,
        raw_bytes: bytes,
        table_name: str,
        limits: DataLimits,
        options: dict[str, Any] | None = None,
    ) -> list[ParsedTable]:
        _validate_xlsx_zip_safety(raw_bytes, limits)
        opts = options or {}
        selected_sheets: set[str] | None = set(opts["sheets"]) if opts.get("sheets") else None

        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        archive = zipfile.ZipFile(io.BytesIO(raw_bytes))
        try:
            sheet_names = wb.sheetnames
            if len(sheet_names) > limits.max_workbook_sheets:
                raise LimitExceededError(
                    f"Workbook has {len(sheet_names)} sheets, exceeding limit of {limits.max_workbook_sheets}"
                )

            results: list[ParsedTable] = []
            used_names: set[str] = set()
            cumulative_bytes = 0
            for sheet_name in sheet_names:
                if selected_sheets is not None and sheet_name not in selected_sheets:
                    continue
                ws = wb[sheet_name]
                merged = MergedCells(archive, ws._worksheet_path)
                numbered = ((n, merged.fill(n, r)) for n, r in enumerate(ws.iter_rows(values_only=True), start=1))
                header_row = next(((n, r) for n, r in numbered if _content_width(r)), None)
                if header_row is None:
                    continue
                raw_headers = header_row[1]

                width = _content_width(raw_headers)
                if width > limits.max_columns_per_dataset:
                    raise LimitExceededError(f"Sheet {sheet_name} exceeds max_columns_per_dataset ({width})")

                col_lists: list[list[Cell]] = [[] for _ in range(width)]
                kept = 0
                for sheet_row, row in numbered:
                    row_width = _content_width(row)
                    if not row_width:
                        continue
                    if row_width > width:
                        if row_width > limits.max_columns_per_dataset:
                            raise LimitExceededError(f"Sheet {sheet_name} exceeds max_columns_per_dataset ({row_width})")
                        col_lists.extend([None] * kept for _ in range(row_width - width))
                        width = row_width
                    kept += 1
                    if kept > limits.max_rows_per_dataset:
                        raise LimitExceededError(f"Sheet {sheet_name} exceeds max_rows_per_dataset")
                    for c_idx in range(width):
                        val = row[c_idx] if c_idx < len(row) else None
                        if val is None or isinstance(val, (int, float)):
                            col_lists[c_idx].append(val)
                        else:
                            s_val = str(val)
                            if len(s_val) > limits.max_chars_per_cell:
                                raise LimitExceededError(
                                    f"Cell at {sheet_name}!R{sheet_row}C{c_idx + 1} exceeds max_chars_per_cell"
                                )
                            col_lists[c_idx].append(s_val)

                headers = clean_column_names([*raw_headers[:width], *[None] * (width - len(raw_headers))])
                arrow_table, col_schemas = infer_typed_table(headers, col_lists, opts.get("date_order"))
                ipc_bytes = serialize_arrow_ipc_checked(arrow_table, limits, cumulative_bytes)
                cumulative_bytes += len(ipc_bytes)
                base_name = f"{table_name}__{clean_label(sheet_name, SHEET_NAME_CHARS)}" if len(sheet_names) > 1 else table_name
                resolved_name, n = base_name, 1
                while resolved_name.casefold() in used_names:
                    n += 1
                    resolved_name = f"{base_name}_{n}"
                used_names.add(resolved_name.casefold())
                results.append(
                    ParsedTable(
                        table_name=resolved_name,
                        arrow_table=arrow_table,
                        columns=col_schemas,
                        ipc_bytes=ipc_bytes,
                    )
                )

            if not results:
                raise ValidationError("Workbook contains no non-empty selected sheets")
            return results
        finally:
            wb.close()
            archive.close()
