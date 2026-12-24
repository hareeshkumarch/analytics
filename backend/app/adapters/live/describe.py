import hashlib
import json
from dataclasses import dataclass
from typing import Any

from psycopg import errors, sql

from app.adapters.live.columns import arrow_type, column_note
from app.adapters.live.session import LiveSession
from app.adapters.parsers.inference import clean_column_names
from app.domain.errors import LimitExceededError, ValidationError
from app.domain.limits import DataLimits
from app.domain.models import ColumnSchema, TableSchema

COUNT_SECONDS = 3
COUNTABLE_ROWS = 5_000_000

FACTS_SQL = sql.SQL(
    """
    SELECT c.reltuples::bigint,
           EXISTS (SELECT 1 FROM pg_catalog.pg_index i WHERE i.indrelid = c.oid AND i.indisprimary),
           has_table_privilege(c.oid, 'SELECT') OR has_any_column_privilege(c.oid, 'SELECT'),
           has_table_privilege(c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE')
    FROM pg_catalog.pg_class c WHERE c.oid = pg_catalog.to_regclass({})
    """
)
READABLE_SQL = sql.SQL("SELECT a.attname FROM pg_catalog.pg_attribute a WHERE a.attrelid = pg_catalog.to_regclass({}) AND a.attnum > 0 AND NOT a.attisdropped AND has_column_privilege(a.attrelid, a.attnum, 'SELECT')")


@dataclass(frozen=True, slots=True)
class DescribedTable:
    schema: TableSchema
    detail: dict[str, Any]
    placed: dict[str, Any]
    warnings: tuple[str, ...]
    can_write: bool


def _row_count(session: LiveSession, relation: sql.Composable, guessed: int) -> tuple[int, bool]:
    if guessed > COUNTABLE_ROWS:
        return guessed, True
    session.allow_seconds(COUNT_SECONDS)
    try:
        with session.connection.transaction():
            ((counted,),) = session.rows(sql.SQL("SELECT COUNT(*) FROM {}").format(relation))
    except errors.QueryCanceled:
        return max(0, guessed), True
    finally:
        session.allow_seconds(session.limits.live_read_timeout_seconds)
    return int(counted), False


def describe_table(session: LiveSession, schema: str, name: str, limits: DataLimits) -> DescribedTable:
    relation = name.removeprefix(f"{schema}.")
    placed_at = sql.Identifier(schema, relation)
    literal = sql.Literal(placed_at.as_string(session.connection))
    found = session.rows(FACTS_SQL.format(literal))
    if not found:
        raise ValidationError(f"Table {name!r} isn't in this database, or its login can't see it.")
    ((guessed, has_key, readable, can_write),) = found
    if not readable:
        raise ValidationError(f"This login may not read {name}.", remediation=f"Run GRANT SELECT ON {placed_at.as_string(session.connection)} TO the login, or leave the table out.")
    allowed = {row[0] for row in session.rows(READABLE_SQL.format(literal))}
    columns = session.columns(schema, relation)
    warnings = [f"{name}.{column.name} is left out: this login may not read it." for column in columns if column.name not in allowed]
    warnings += [f"{name}.{column.name} is left out: it holds {column.declared} values." for column in columns if column.name in allowed and arrow_type(column.declared) is None]
    kept = [column for column in columns if column.name in allowed and arrow_type(column.declared) is not None]
    if not kept:
        raise ValidationError(f"{name} has no column this login can read.")
    if len(kept) > limits.max_columns_per_dataset:
        raise LimitExceededError(f"{name} has {len(kept)} columns; a table can have {limits.max_columns_per_dataset} at most.")
    rows, estimated = _row_count(session, placed_at, guessed)
    details: list[dict[str, Any]] = [
        {
            "name": clean,
            "type": str(arrow_type(column.declared)),
            "nullable": column.nullable,
            "leading_zero_id": False,
            "currency": None,
            "source_name": column.name,
            "source_type": column.declared,
            **({"note": note} if (note := column_note(column.declared)) else {}),
        }
        for clean, column in zip(clean_column_names([column.name for column in kept]), kept, strict=True)
    ]
    shown = f"{schema}.{relation}"
    return DescribedTable(
        schema=TableSchema(
            table_name=shown,
            columns=tuple(ColumnSchema(name=d["name"], arrow_type=d["type"], nullable=d["nullable"]) for d in details),
            row_count=rows,
            normalized_bytes=0,
        ),
        detail={"name": shown, "row_count": rows, "row_count_estimated": estimated, "normalized_bytes": 0, "columns": details},
        placed={"schema": schema, "relation": relation, "has_key": has_key},
        warnings=tuple(warnings),
        can_write=can_write,
    )


def fingerprint(tables: list[DescribedTable]) -> str:
    held = [[table.placed["schema"], table.placed["relation"], [[c["source_name"], c["type"]] for c in table.detail["columns"]]] for table in tables]
    return hashlib.sha256(json.dumps(sorted(held)).encode("utf-8")).hexdigest()


def differences(before: list[dict[str, Any]], now: list[dict[str, Any]]) -> list[str]:
    changes: list[str] = []
    current = {table["name"]: table for table in now}
    for table in before:
        after = current.get(table["name"])
        if after is None:
            changes.append(f"{table['name']} is gone.")
            continue
        old = {column["name"]: column for column in table["columns"]}
        new = {column["name"]: column for column in after["columns"]}
        changes += [f"{table['name']}.{name} is gone." for name in old if name not in new]
        changes += [f"{table['name']}.{name} is new." for name in new if name not in old]
        changes += [
            f"{table['name']}.{name} now holds {new[name]['source_type']} values; it held {column['source_type']}."
            for name, column in old.items()
            if name in new and new[name]["type"] != column["type"]
        ]
    return changes
