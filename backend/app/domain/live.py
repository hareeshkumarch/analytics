from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class LiveColumn:
    name: str
    source_name: str
    source_type: str
    arrow_type: str
    nullable: bool = True


@dataclass(frozen=True, slots=True)
class LiveTable:
    name: str
    schema: str
    relation: str
    columns: tuple[LiveColumn, ...]
    row_count: int = 0
    estimated: bool = False
    has_key: bool = False

    def column(self, name: str) -> LiveColumn:
        return next(column for column in self.columns if column.name == name)


def is_live(snapshot: dict[str, Any] | None) -> bool:
    return bool((snapshot or {}).get("live"))


def live_table(snapshot: dict[str, Any], name: str) -> LiveTable | None:
    detail = next((t for t in snapshot.get("table_details") or [] if t["name"] == name), None)
    placed = ((snapshot.get("live") or {}).get("tables") or {}).get(name)
    if detail is None or placed is None:
        return None
    return LiveTable(
        name=name,
        schema=placed["schema"],
        relation=placed["relation"],
        columns=tuple(
            LiveColumn(c["name"], c["source_name"], c["source_type"], c["type"], bool(c.get("nullable", True)))
            for c in detail["columns"]
        ),
        row_count=int(detail.get("row_count") or 0),
        estimated=bool(detail.get("row_count_estimated")),
        has_key=bool(placed.get("has_key")),
    )
