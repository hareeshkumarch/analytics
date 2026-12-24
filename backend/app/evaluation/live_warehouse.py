import json
from dataclasses import dataclass, replace
from io import BytesIO
from typing import Any

import psycopg
import pyarrow as pa
import pyarrow.csv as pa_csv
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from app.application.ports.providers import ModelRequest
from app.application.services.text_scan import Token, replace_tokens
from app.evaluation.players import Seat
from app.evaluation.warehouse import Warehouse

SCHEMA = "evaluated"
PREFIX = f"{SCHEMA}."
TABLE_KEYS = frozenset({"table_id", "left_table_id", "right_table_id"})


def _postgres_type(kind: pa.DataType) -> str:
    if pa.types.is_decimal(kind):
        return f"numeric({kind.precision}, {kind.scale})"
    if pa.types.is_timestamp(kind):
        return "timestamptz" if kind.tz else "timestamp"
    if pa.types.is_integer(kind):
        return "bigint"
    if pa.types.is_floating(kind):
        return "double precision"
    if pa.types.is_boolean(kind):
        return "boolean"
    return "date" if pa.types.is_date(kind) else "text"


def write_postgres(warehouse: Warehouse, url: str) -> None:
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(SCHEMA)))
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(SCHEMA)))
        for name, table in warehouse.tables.items():
            place = sql.Identifier(SCHEMA, name)
            columns = sql.SQL(", ").join(sql.SQL("{} {}").format(sql.Identifier(f.name), sql.SQL(_postgres_type(f.type))) for f in table.schema)
            connection.execute(sql.SQL("CREATE TABLE {} ({})").format(place, columns))
            written = BytesIO()
            pa_csv.write_csv(table, written, pa_csv.WriteOptions(include_header=False))
            with connection.cursor() as cur, cur.copy(sql.SQL("COPY {} FROM STDIN (FORMAT csv)").format(place)) as copied:
                copied.write(written.getvalue())
        connection.execute("ANALYZE")


def connection_form(url: str) -> dict[str, Any]:
    parts = conninfo_to_dict(url)
    return {
        "family": "postgresql",
        "config": {
            "host": str(parts.get("host") or "127.0.0.1"),
            "port": int(parts.get("port") or 5432),
            "database": str(parts.get("dbname") or "postgres"),
            "schema": SCHEMA,
            "sslmode": "disable",
        },
        "credentials": {"username": str(parts.get("user") or ""), "password": str(parts.get("password") or "")},
    }


def _placed(value: Any, tables: frozenset[str], key: str = "") -> Any:
    if isinstance(value, dict):
        return {name: _placed(inner, tables, name) for name, inner in value.items()}
    if isinstance(value, list):
        return [_placed(inner, tables, key) for inner in value]
    if not isinstance(value, str):
        return value
    is_table = key in TABLE_KEYS and value in tables
    is_column_beside = key not in TABLE_KEYS and value.partition(".")[0] in tables and value.partition(".")[2]
    return f"{PREFIX}{value}" if is_table or is_column_beside else value


def without_schema(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str).replace(PREFIX, ""))


@dataclass
class LiveSeat(Seat):
    seat: Seat
    tables: frozenset[str]

    def play(self, request: ModelRequest) -> tuple[str, list[tuple[str, dict[str, Any]]]]:
        text, calls = self.seat.play(replace(request, messages=without_schema(request.messages)))
        placed = replace_tokens(text, ("sealed",), self._sealed)
        return placed, [(name, _placed(arguments, self.tables)) for name, arguments in calls]

    def _sealed(self, token: Token) -> str:
        return "{{" + f"{token.ids[0]}.r{token.row}.{_placed(token.column, self.tables)}" + "}}"
