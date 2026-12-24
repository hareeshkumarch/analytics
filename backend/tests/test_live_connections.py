import os
import threading
import time
from dataclasses import replace
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import select

from app.adapters.connectors.database_access import database_access
from app.adapters.connectors.destination_policy import DestinationPolicy, validate_and_resolve_host
from app.adapters.live.engine import LiveQueryEngine
from app.adapters.live.session import TooManyRowsError
from app.adapters.persistence.orm_models import CredentialRefRow
from app.api.main import create_app
from app.api.routes.live import CAN_WRITE_WARNING
from app.bootstrap.container import build_container
from app.domain.errors import DomainError, LiveSchemaChangedError, LiveSourceError, QueryTimeoutError, SecurityPolicyError
from app.domain.limits import DEFAULT_DATA_LIMITS
from app.domain.query_ir import parse_query_ir
from tests.live_support import B, LiveCase

ORDERS = """
CREATE TABLE orders (id bigint PRIMARY KEY, region text, amount numeric(12, 2), placed_at timestamptz);
INSERT INTO orders SELECT n, CASE WHEN n % 2 = 0 THEN 'north' ELSE 'south' END, n, now() - n * interval '1 hour' FROM generate_series(1, 100) AS n;
CREATE VIEW open_orders AS SELECT id, amount FROM orders WHERE id <= 10;
CREATE TABLE notes (note text);
"""
DEFAULT = "/api/v1/workspaces/default"


class TestLiveConnections(LiveCase):
    TABLES = ORDERS

    def total(self, table: str = "orders", **query: Any) -> Any:
        ir = parse_query_ir({"operation": "aggregate", "purpose": "Total", "table_id": self.named(table), "metrics": [{"alias": "total", "func": "sum", "field_id": "amount"}], **query})
        return self.engine.run(self.live, ir, "sem", 100)[0]

    def limited(self, **limits: Any) -> None:
        live = self.engine._live
        live._limits = replace(DEFAULT_DATA_LIMITS, **limits)

    def saved_logins(self) -> list[CredentialRefRow]:
        with self.app.state.session_factory() as session:
            return list(session.scalars(select(CredentialRefRow)))

    def test_an_answer_follows_the_database_without_a_new_import(self) -> None:
        self.live = self.record(self.connect("orders"))
        self.assertEqual(self.total().rows, ((5050,),))
        self.admin.execute("INSERT INTO orders VALUES (101, 'north', 50, now())")
        found = self.total()
        self.assertEqual(found.rows, ((5100,),))
        self.assertTrue(found.read_at)
        self.assertIn("SUM", found.live_reads[0])

    def test_a_view_and_an_empty_table_can_be_read(self) -> None:
        connected = self.connect("open_orders", "notes")
        self.live = self.record(connected)
        self.assertEqual(self.total("open_orders").rows, ((55,),))
        preview = self.client.get(f"{B}/snapshots/{connected['snapshot']['snapshot_id']}/preview", params={"table": self.named("notes")})
        self.assertEqual((preview.status_code, preview.json()["rows"]), (200, []))

    def test_the_login_is_stored_encrypted_and_never_shown(self) -> None:
        user, password = self.login()
        self.admin.execute(sql.SQL("GRANT SELECT ON orders TO {}").format(sql.Identifier(user)))
        connected = self.connect("orders", user=user, password=password)
        self.assertNotIn(password, str(connected))
        self.assertNotIn(password, str(self.record(connected)))
        self.assertNotIn(password, self.client.get(f"{B}/snapshots").text)
        (saved,) = self.saved_logins()
        self.assertNotIn(password, saved.encrypted_payload)
        self.assertNotIn(user, saved.encrypted_payload)

    def test_deleting_the_last_version_forgets_the_login(self) -> None:
        first, second = self.connect("orders"), self.connect("orders")
        self.assertEqual(first["snapshot"]["source_id"], second["snapshot"]["source_id"])
        self.assertEqual(len(self.saved_logins()), 1)
        for connected, left in ((first, 1), (second, 0)):
            self.assertIn(self.client.delete(f"{B}/snapshots/{connected['snapshot']['snapshot_id']}").status_code, (200, 204))
            self.assertEqual(len(self.saved_logins()), left)

    def test_nothing_can_be_written_through_a_live_connection(self) -> None:
        connected = self.connect("orders")
        self.assertIn(CAN_WRITE_WARNING, connected["snapshot"]["diagnostics"]["warnings"])
        connections = self.app.state.api_context.live_connections
        for attempt in ("DELETE FROM {}", "UPDATE {} SET amount = 0", "SET default_transaction_read_only = off; DELETE FROM {}"):
            session = connections.open(self.record(connected), 5)
            with self.assertRaises(Exception) as refused:
                session.execute(sql.SQL(attempt).format(sql.Identifier(self.schema, "orders")))
            session.close()
            self.assertEqual(type(refused.exception).__name__, "ReadOnlySqlTransaction")
        self.assertEqual(self.admin.execute("SELECT COUNT(*) FROM orders").fetchone(), (100,))

    def test_a_read_only_login_gets_no_warning(self) -> None:
        user, password = self.login()
        self.admin.execute(sql.SQL("GRANT SELECT (id, amount) ON orders TO {}").format(sql.Identifier(user)))
        connected = self.connect("orders", user=user, password=password)
        warnings = connected["snapshot"]["diagnostics"]["warnings"]
        self.assertNotIn(CAN_WRITE_WARNING, warnings)
        self.assertEqual(sum("may not read it" in warning for warning in warnings), 2)
        refused = self.post_live("notes", user=user, password=password)
        self.assertEqual(refused.status_code, 422)
        self.assertIn("may not read", refused.text)

    def test_a_slow_query_stops_at_the_time_limit(self) -> None:
        self.admin.execute("CREATE VIEW slow AS SELECT id, amount FROM orders, pg_sleep(20)")
        self.live = self.record(self.connect("orders"))
        self.live["live"]["tables"][self.named("orders")]["relation"] = "slow"
        self.limited(live_read_timeout_seconds=1)
        started = time.monotonic()
        with self.assertRaises(QueryTimeoutError):
            self.total()
        self.assertLess(time.monotonic() - started, 5)
        running = self.admin.execute("SELECT COUNT(*) FROM pg_stat_activity WHERE application_name = 'stitch-live' AND state = 'active' AND query LIKE %s", (f"%{self.schema}%",)).fetchone()
        self.assertEqual(running, (0,))

    def test_a_dropped_connection_is_tried_once_more(self) -> None:
        self.live = self.record(self.connect("orders"))
        connections = self.app.state.api_context.live_connections
        opened: list[Any] = []
        open_one = connections.open

        def drops_first(snapshot: dict[str, Any], seconds: int) -> Any:
            session = open_one(snapshot, seconds)
            opened.append(session)
            if len(opened) == 1:
                self.admin.execute("SELECT pg_terminate_backend(%s)", (session.info.backend_pid,))
            return session

        with patch.object(connections, "open", drops_first):
            self.assertEqual(self.total().rows, ((5050,),))
        self.assertEqual(len(opened), 2)

    def test_an_unreachable_database_says_so_without_its_address(self) -> None:
        self.live = self.record(self.connect("orders"))
        config = self.form()
        self.app.state.api_context.live_connections.save("ws1", self.live["source_id"], {**config["config"], "database": "no_such_place"}, config["credentials"])
        with self.assertRaises(LiveSourceError) as failed:
            self.total()
        self.assertNotIn("no_such_place", str(failed.exception))

    def test_a_changed_table_stops_the_answer_and_a_check_updates_the_dataset(self) -> None:
        connected = self.connect("orders", "notes")
        self.live = self.record(connected)
        self.admin.execute("DROP VIEW open_orders; ALTER TABLE orders ALTER COLUMN amount TYPE text; ALTER TABLE orders ADD COLUMN shop text; DROP TABLE notes")
        with self.assertRaises(LiveSchemaChangedError):
            self.total()
        checked = self.client.post(f"{B}/snapshots/{connected['snapshot']['snapshot_id']}/live/check")
        self.assertEqual(checked.status_code, 200, checked.text)
        changes = " ".join(checked.json()["changes"])
        for part in ("notes is gone", "orders.shop is new", "orders.amount now holds text"):
            self.assertIn(part, changes)
        self.assertEqual(checked.json()["snapshot"]["version"], 2)
        again = self.client.post(f"{B}/snapshots/{checked.json()['snapshot']['snapshot_id']}/live/check")
        self.assertEqual(again.json()["changes"], [])

    def test_a_column_nobody_asked_about_can_change(self) -> None:
        self.live = self.record(self.connect("orders"))
        self.admin.execute("ALTER TABLE orders DROP COLUMN region")
        self.assertEqual(self.total().rows, ((5050,),))
        with self.assertRaises(LiveSchemaChangedError):
            self.total(group_by=["region"])

    def test_a_read_that_is_too_large_is_refused_but_totals_still_work(self) -> None:
        self.live = self.record(self.connect("orders"))
        self.limited(live_max_rows=50)
        spread = parse_query_ir({"operation": "distribution", "purpose": "Spread", "table_id": self.named("orders"), "field_id": "amount"})
        with self.assertRaises(TooManyRowsError):
            self.engine.run(self.live, spread, "sem", 100)
        self.limited(live_max_bytes=100)
        with self.assertRaises(TooManyRowsError):
            self.engine.run(self.live, spread, "sem", 100)
        self.assertEqual(self.total().rows, ((5050,),))

    def test_losing_permission_is_explained(self) -> None:
        user, password = self.login()
        self.admin.execute(sql.SQL("GRANT SELECT ON orders TO {}").format(sql.Identifier(user)))
        self.live = self.record(self.connect("orders", user=user, password=password))
        self.admin.execute(sql.SQL("REVOKE SELECT ON orders FROM {}").format(sql.Identifier(user)))
        with self.assertRaises(DomainError) as refused:
            self.total()
        self.assertEqual(refused.exception.code, "live_permission_denied")

    def test_only_so_many_questions_read_at_once(self) -> None:
        self.live = self.record(self.connect("orders"))
        connections = self.app.state.api_context.live_connections
        most, busy, lock, open_one = [0], [0], threading.Lock(), connections.open

        class Counted:
            def __init__(self, session: Any) -> None:
                self._session = session

            def __getattr__(self, name: str) -> Any:
                return getattr(self._session, name)

            def close(self) -> None:
                with lock:
                    busy[0] -= 1
                self._session.close()

        def counted(snapshot: dict[str, Any], seconds: int) -> Any:
            with lock:
                busy[0] += 1
                most[0] = max(most[0], busy[0])
            time.sleep(0.05)
            return Counted(open_one(snapshot, seconds))

        with patch.object(connections, "open", counted):
            asking = [threading.Thread(target=self.total) for _ in range(12)]
            for one in asking:
                one.start()
            for one in asking:
                one.join()
        self.assertLessEqual(most[0], DEFAULT_DATA_LIMITS.live_connections_per_source)

    def test_a_changed_key_or_missing_login_says_to_connect_again(self) -> None:
        self.live = self.record(self.connect("orders"))
        with patch.dict(os.environ, {"APP_MASTER_KEY": "x" * 43 + "="}):
            with self.assertRaises(LiveSourceError) as failed:
                self.total()
        self.assertIn("APP_MASTER_KEY", str(failed.exception))
        self.app.state.api_context.live_connections.forget("ws1", self.live["source_id"])
        with self.assertRaises(LiveSourceError):
            self.total()

    def test_what_cannot_be_connected_is_refused(self) -> None:
        self.assertEqual(self.post_live("missing").status_code, 422)
        self.assertEqual(self.post_live().status_code, 422)
        self.assertGreaterEqual(self.post_live("orders", password="wrong").status_code, 400)
        self.assertGreaterEqual(self.post_live("orders", port=5433).status_code, 400)
        form = {**self.form(), "family": "mysql", "selected_tables": ["orders"]}
        self.assertGreaterEqual(self.client.post(f"{B}/connectors/live", json=form).status_code, 400)
        self.assertEqual(self.client.get(f"{B}/snapshots").json()["snapshots"], [])

    def test_a_viewer_can_ask_but_not_connect(self) -> None:
        with patch.dict(os.environ, {"SIGN_IN": "required"}):
            self.app = create_app(self.app.state.container)
            self.client = TestClient(self.app)
            owner = {"email": "owner@example.com", "password": "a long enough passphrase"}
            viewer = {"email": "viewer@example.com", "password": "a third long passphrase"}
            self.assertEqual(self.post_live("orders", base=DEFAULT).status_code, 401)
            self.assertEqual(self.client.post("/api/v1/auth/first-account", json=owner).status_code, 201)
            connected = self.post_live("orders", base=DEFAULT)
            self.assertEqual(connected.status_code, 201, connected.text)
            self.client.post(f"{DEFAULT}/members", json={**viewer, "role": "viewer"})
            self.client.post("/api/v1/auth/sign-out")
            self.client.post("/api/v1/auth/sign-in", json=viewer)
            snapshot = f"{DEFAULT}/snapshots/{connected.json()['snapshot']['snapshot_id']}"
            self.assertEqual(self.post_live("orders", base=DEFAULT).status_code, 403)
            self.assertEqual(self.client.post(f"{snapshot}/live/check").status_code, 403)
            self.assertEqual(self.client.get(f"{snapshot}/preview", params={"table": self.named("orders")}).status_code, 200)


class TestDatabaseAccess(LiveCase):
    def test_the_operator_chooses_ports_and_private_hosts(self) -> None:
        with patch.dict(os.environ, {"POSTGRES_PORTS": "5432, 6543", "PRIVATE_DATABASE_HOSTS": "Localhost"}):
            access = database_access()
        self.assertEqual(access.postgres_ports, (5432, 6543))
        policy: DestinationPolicy = access.policy(access.postgres_ports)
        self.assertTrue(validate_and_resolve_host("localhost", 6543, policy).addresses)
        for host, port in (("127.0.0.1", 5432), ("localhost", 5433), ("169.254.169.254", 5432)):
            with self.assertRaises(SecurityPolicyError):
                validate_and_resolve_host(host, port, policy)
        with patch.dict(os.environ, {"POSTGRES_PORTS": "abc"}), self.assertRaises(ValueError):
            build_container()

    def test_an_empty_list_of_private_hosts_allows_none(self) -> None:
        with patch.dict(os.environ, {"PRIVATE_DATABASE_HOSTS": ""}):
            self.assertEqual(database_access().private_hosts, ())
        self.assertIsInstance(self.engine._live, LiveQueryEngine)
