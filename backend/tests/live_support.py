import os
import tempfile
import unittest
import uuid
from typing import Any

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from app.api.main import create_app
from app.bootstrap.container import build_container

PG_URL = os.environ.get("TEST_POSTGRES_URL", "").replace("+psycopg", "")
B = "/api/v1/workspaces/ws1"


@unittest.skipUnless(PG_URL, "TEST_POSTGRES_URL is not set")
class LiveCase(unittest.TestCase):
    TABLES = ""

    def setUp(self) -> None:
        self.schema = f"live_{uuid.uuid4().hex[:10]}"
        self.admin = psycopg.connect(PG_URL, autocommit=True)
        self.addCleanup(self.admin.close)
        self.admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(lambda: self.admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema))))
        self.admin.execute(sql.SQL("SET search_path = {}").format(sql.Identifier(self.schema)))
        if self.TABLES:
            self.admin.execute(self.TABLES)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_app(build_container(artifact_root=folder.name))
        self.client = TestClient(self.app)

    @property
    def engine(self) -> Any:
        return self.app.state.api_context.get_query_engine()

    def form(self, user: str = "", password: str = "", **config: Any) -> dict[str, Any]:
        parts = conninfo_to_dict(PG_URL)
        place = {"host": parts.get("host"), "port": int(parts.get("port") or 5432), "database": parts.get("dbname"), "schema": self.schema, "sslmode": "disable"}
        login = {"username": user or parts.get("user"), "password": password or parts.get("password") or ""}
        return {"family": "postgresql", "config": {**place, **config}, "credentials": login}

    def post_live(self, *tables: str, base: str = B, **form: Any) -> Any:
        return self.client.post(f"{base}/connectors/live", json={**self.form(**form), "selected_tables": [self.named(table) for table in tables]})

    def connect(self, *tables: str, **form: Any) -> dict[str, Any]:
        res = self.post_live(*tables, **form)
        self.assertEqual(res.status_code, 201, res.text)
        connected: dict[str, Any] = res.json()
        return connected

    def record(self, connected: dict[str, Any]) -> dict[str, Any]:
        found: dict[str, Any] = self.app.state.api_context.snapshot_record(connected["snapshot"]["snapshot_id"])
        return found

    def approve(self, published: dict[str, Any], base: str = B) -> None:
        url = f"{base}/semantics/{published['snapshot']['snapshot_id']}/approve"
        self.assertEqual(self.client.post(url, json={"expected_version": published["semantics"]["version"]}).status_code, 200)

    def named(self, table: str) -> str:
        return f"{self.schema}.{table}"

    def login(self) -> tuple[str, str]:
        name, password = f"reader_{uuid.uuid4().hex[:8]}", uuid.uuid4().hex
        self.admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(name), sql.Literal(password)))
        self.admin.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(self.schema), sql.Identifier(name)))

        def drop() -> None:
            self.admin.execute(sql.SQL("DROP OWNED BY {0}; DROP ROLE {0}").format(sql.Identifier(name)))

        self.addCleanup(drop)
        return name, password
