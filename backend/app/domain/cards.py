from typing import Any, Literal, NotRequired, TypedDict

from app.domain.column_types import ColumnKind

# A card of one result is pinned as its evidence id, or as evidence id, this separator and the column of its figure.
PART_SEPARATOR = "/"
DatesMode = Literal["rolling", "fixed", "none"]
CompareMode = Literal["answer", "previous_period", "previous_year", "baseline", "none"]


class RowPick(TypedDict):
    by: Literal["index", "end", "label", "max", "min", "all", "first", "last"]
    index: NotRequired[int]
    count: NotRequired[int]
    labels: NotRequired[dict[str, Any]]


class CellRef(TypedDict):
    source: str
    column: str | None
    row: RowPick


class CardFigure(CellRef):
    style: str
    factor: int
    signed: bool
    power: NotRequired[int]


class DateSlot(TypedDict):
    target: str
    lower: int | None
    upper: int | None
    period: dict[str, Any]


class CardQuery(TypedDict):
    key: str
    ir: dict[str, Any]
    dates: list[DateSlot]


class DerivedValue(TypedDict):
    key: str
    operation: str
    purpose: str
    inputs: list[CellRef]


class CardDates(TypedDict):
    mode: DatesMode
    can_roll: bool


class CardCompare(TypedDict):
    mode: CompareMode
    start: NotRequired[str]
    end: NotRequired[str]


class CardSpec(TypedDict):
    run_id: str
    queries: list[CardQuery]
    derived: list[DerivedValue]
    headline: CardFigure | None
    figures: list[CardFigure]
    charts: list[str]
    tables: list[str]
    columns: dict[str, dict[str, ColumnKind]]
    dates: CardDates
    compare: NotRequired[CardCompare]
