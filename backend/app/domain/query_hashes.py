import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from app.domain.query_ir import QueryIR


def query_hash(ir: QueryIR) -> str:
    payload = json.dumps(asdict(ir), sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def rows_hash(columns: tuple[str, ...], rows: Sequence[tuple[Any, ...]]) -> str:
    payload = json.dumps({"columns": columns, "rows": rows}, default=str).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
