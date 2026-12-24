from decimal import Decimal
from typing import Any, Callable

from app.evaluation.grading import normal
from app.evaluation.players import Results

COMPLETED = ["completed", "COMPLETED", "Completed"]
Call = tuple[str, dict[str, Any]]
Writer = Callable[[Results], str]


def query(**ir: Any) -> Call:
    return ("run_query_ir", ir)


def calculate(results: Results, operation: str, purpose: str, *values: tuple[int, int, str] | dict[str, Any]) -> Call:
    listed = [
        value if isinstance(value, dict) else {"evidence_id": results[value[0]]["evidence_id"], "row": value[1], "column": value[2]}
        for value in values
    ]
    return ("calculate", {"operation": operation, "purpose": purpose, "values": listed})


def days(start: str, end: str) -> dict[str, Any]:
    return {"days": {"start": start, "end": end}}


def between(field_id: str, first: str, last: str) -> list[dict[str, Any]]:
    return [{"field_id": field_id, "op": "gte", "value": first}, {"field_id": field_id, "op": "lte", "value": last}]


def one_of(field_id: str, values: list[str]) -> dict[str, Any]:
    return {"field_id": field_id, "op": "in", "value": values}


def figure(value: Any, percent: bool = False) -> str:
    number = Decimal(str(value))
    if percent:
        return f"{number * 100:.1f}%"
    return f"{number:,.0f}" if number == number.to_integral_value() else f"{number:,.2f}"


def raw(result: dict[str, Any], column: str, row: int = 0) -> Any:
    if "rows" not in result:
        return result["result"]
    return result["rows"][row][result["columns"].index(column)]


def shown(result: dict[str, Any], column: str, row: int = 0, percent: bool = False) -> str:
    if result.get("rows_withheld"):
        return "{{" + f"{result['evidence_id']}.r{row}.{column}" + "}}"
    value = raw(result, column, row)
    number = normal(value)
    return figure(number, percent) if isinstance(number, Decimal) else str(value)


def cite(result: dict[str, Any]) -> str:
    return f"[{result['evidence_id']}]"


def failure(results: Results) -> str | None:
    failed = [r for r in results if r.get("status") not in ("success", "empty")]
    if failed:
        return f"I couldn't get this from the data: {failed[0].get('safe_message') or failed[0].get('message') or failed[0].get('status')}"
    if results and not results[-1].get("row_count", 1):
        return "No rows matched this question in the data."
    return None


def headline(lead: str, column: str, tail: str = "", percent: bool = False, index: int = -1) -> Writer:
    def write(results: Results) -> str:
        if problem := failure(results):
            return problem
        result = results[index]
        return f"{lead} **{shown(result, column, 0, percent)}** {cite(result)}{tail}".strip()

    return write


def listing(lead: str, label: str | tuple[str, ...], column: str, percent: bool = False, index: int = -1) -> Writer:
    labels = (label,) if isinstance(label, str) else label

    def write(results: Results) -> str:
        if problem := failure(results):
            return problem
        result = results[index]
        count = int(result.get("row_count") or 0)
        parts = [f"{' '.join(shown(result, name, row) for name in labels)}: {shown(result, column, row, percent)}" for row in range(count)]
        first = " ".join(shown(result, name) for name in labels)
        return f"{lead} {first} is at **{shown(result, column, 0, percent)}** {cite(result)}. All of them: {'; '.join(parts)} {cite(result)}."

    return write


def said(text: str) -> Writer:
    return lambda results: failure(results) or text
