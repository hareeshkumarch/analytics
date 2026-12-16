import os
import tempfile
import unittest
import uuid
from decimal import Decimal
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy.exc import DataError, IntegrityError, OperationalError

from app.adapters.persistence.database import create_db_engine, create_session_factory, ensure_conversation, ensure_workspace
from app.api.main import create_app
from app.application.services.routing_service import routing_policy_from_saved
from app.bootstrap.container import build_container
from app.domain.providers import ProviderId


def _db_down(*args, **kwargs):
    raise OperationalError("SELECT 1", {}, Exception("connection refused"))


class TestDatabaseUrlRequired(unittest.TestCase):
    def test_missing_database_url_fails_outside_tests(self) -> None:
        with patch.dict(os.environ, {"TESTING": "0"}, clear=False):
            os.environ.pop("DATABASE_URL", None)
            with self.assertRaises(RuntimeError) as ctx:
                create_db_engine()
        self.assertIn("DATABASE_URL", str(ctx.exception))


class TestDatabaseErrorsAreReported(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["APP_MASTER_KEY"] = Fernet.generate_key().decode("utf-8")
        self._td = tempfile.TemporaryDirectory()
        self.container = build_container(artifact_root=self._td.name)
        self.app = create_app(self.container, session_factory=create_session_factory(create_db_engine("sqlite:///:memory:")))
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self._td.cleanup()

    def _assert_unavailable(self, response) -> None:
        self.assertEqual(response.status_code, 503, response.text)
        body = response.json()
        self.assertEqual(body["code"], "persistence_unavailable")
        self.assertTrue(body["retryable"])
        self.assertIn("PostgreSQL", body["remediation"])

    def test_reads_fail_instead_of_serving_memory(self) -> None:
        with patch.object(self.app.state.repo_runs, "list_runs", _db_down):
            self._assert_unavailable(self.client.get("/api/v1/workspaces/ws1/runs"))
        with patch.object(self.app.state.repo_runs, "usage_rows", _db_down):
            self._assert_unavailable(self.client.get("/api/v1/workspaces/ws1/usage"))
        with patch.object(self.app.state.repo_pins, "list_pins", _db_down):
            self._assert_unavailable(self.client.get("/api/v1/workspaces/ws1/pins"))
        with patch.object(self.app.state.repo_creds, "list_active_credentials", _db_down):
            self._assert_unavailable(self.client.get("/api/v1/workspaces/ws1/providers"))
        with patch.object(self.app.state.repo_routing, "get_policy", _db_down):
            self._assert_unavailable(self.client.get("/api/v1/workspaces/ws1/routing"))

    def test_failed_key_save_is_not_reported_as_configured(self) -> None:
        with patch.object(self.app.state.repo_creds, "save_credential", _db_down):
            response = self.client.put(
                "/api/v1/workspaces/ws1/settings/provider-key",
                json={"provider_id": "openai", "api_key": "sk-test-never-stored"},
            )
        self._assert_unavailable(response)
        self.assertNotEqual(self.container.routing_service.api_key_for(ProviderId.OPENAI, "ws1"), "sk-test-never-stored")

    def test_failed_run_create_is_not_reported_as_queued(self) -> None:
        with patch.object(self.app.state.repo_runs, "create_run", _db_down):
            response = self.client.post("/api/v1/workspaces/ws1/runs", json={"question": "Total sales?"})
        self._assert_unavailable(response)
        self.assertEqual(self.app.state.runs, {})

    def test_failed_routing_save_is_not_reported_as_saved(self) -> None:
        with patch.object(self.app.state.repo_routing, "save_policy", _db_down):
            response = self.client.put("/api/v1/workspaces/ws1/routing", json={"expected_version": 1, "preset": "cost"})
        self._assert_unavailable(response)
        self.assertEqual(self.app.state.routing_policies["ws1"].preset.value, "balanced")

    def test_run_fails_closed_when_cost_policy_cannot_load(self) -> None:
        with patch.object(self.app.state.repo_routing, "get_policy", _db_down):
            created = self.client.post(
                "/api/v1/workspaces/ws1/runs",
                json={"question": "Total sales?", "execute_inline": True},
            )
        self.assertEqual(created.status_code, 202)
        run = self.client.get(f"/api/v1/workspaces/ws1/runs/{created.json()['run_id']}").json()
        self.assertEqual(run["status"], "failed")
        self.assertIn("cost limit", run["error"])


class TestRoutingPolicyRoundTrip(unittest.TestCase):
    def test_saved_policy_survives_restart_including_a_removed_ceiling(self) -> None:
        sf = create_session_factory(create_db_engine("sqlite:///:memory:"))
        with tempfile.TemporaryDirectory() as td:
            first = TestClient(create_app(build_container(artifact_root=td), session_factory=sf))
            saved = first.put(
                "/api/v1/workspaces/ws1/routing",
                json={"expected_version": 1, "hard_cost_ceiling_usd": "1.50"},
            )
            self.assertEqual(saved.status_code, 200)
            removed = first.put(
                "/api/v1/workspaces/ws1/routing",
                json={"expected_version": saved.json()["policy_version"], "hard_cost_ceiling_usd": None},
            )
            self.assertIsNone(removed.json()["hard_cost_ceiling_usd"])

            restarted_app = create_app(build_container(artifact_root=td), session_factory=sf)
            restarted = TestClient(restarted_app).get("/api/v1/workspaces/ws1/routing").json()
            self.assertIsNone(restarted["hard_cost_ceiling_usd"])
            self.assertEqual(restarted["policy_version"], removed.json()["policy_version"])

    def test_unsaved_workspace_uses_default_ceiling(self) -> None:
        container = build_container(artifact_root=tempfile.gettempdir())
        default = container.default_routing_policy
        self.assertIs(routing_policy_from_saved(None, default), default)
        loaded = routing_policy_from_saved({"policy_version": 3, "hard_cost_ceiling_usd": "0.75"}, default)
        self.assertEqual(loaded.hard_cost_ceiling_usd, Decimal("0.75"))
        self.assertEqual(loaded.allowed_providers, default.allowed_providers)


class TestDatabaseErrorsMapToTheirCause(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["APP_MASTER_KEY"] = Fernet.generate_key().decode("utf-8")
        self._td = tempfile.TemporaryDirectory()
        self.app = create_app(
            build_container(artifact_root=self._td.name),
            session_factory=create_session_factory(create_db_engine("sqlite:///:memory:")),
        )
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_bad_workspace_ids_are_refused_before_the_database(self) -> None:
        for workspace_id in ("w" * 65, "a%20b", "-lead", "%2E%2E"):
            response = self.client.get(f"/api/v1/workspaces/{workspace_id}/runs")
            self.assertEqual(response.status_code, 422, workspace_id)
            self.assertEqual(response.json()["code"], "validation_error")
            self.assertIn("path.workspace_id", response.json()["field_errors"])
        self.assertEqual(self.client.get(f"/api/v1/workspaces/{'w' * 64}/runs").status_code, 200)

    def test_uncaught_database_errors_get_an_envelope_instead_of_a_500(self) -> None:
        with patch.object(self.app.state.repo_runs, "get_run", _db_down):
            response = self.client.get("/api/v1/workspaces/ws1/runs/run_x")
        self.assertEqual(response.status_code, 503, response.text)
        self.assertEqual(response.json()["code"], "persistence_unavailable")

    def test_conflicting_or_bad_values_are_not_reported_as_an_outage(self) -> None:
        def clash(*args, **kwargs):
            raise IntegrityError("INSERT", {}, Exception("duplicate key"))

        def too_long(*args, **kwargs):
            raise DataError("INSERT", {}, Exception("value too long"))

        for fault, status, code in ((clash, 409, "write_conflict"), (too_long, 422, "validation_error")):
            with patch.object(self.app.state.repo_runs, "create_run", fault):
                response = self.client.post("/api/v1/workspaces/ws1/runs", json={"question": "Total sales?"})
            self.assertEqual((response.status_code, response.json()["code"]), (status, code), response.text)


class TestWorkspaceCreationRace(unittest.TestCase):
    def _race(self, url: str) -> None:
        sf = create_session_factory(create_db_engine(url))
        workspace_id, conversation_id = f"ws_{uuid.uuid4().hex[:8]}", f"c_{uuid.uuid4().hex[:8]}"
        with sf() as first:
            ensure_conversation(first, workspace_id, conversation_id)
            first.commit()
        with sf() as late:
            real_get = late.get
            seen: set[str] = set()

            def stale_get(entity, ident, **kwargs):
                if ident not in seen:
                    seen.add(ident)
                    return None
                return real_get(entity, ident, **kwargs)

            with patch.object(late, "get", stale_get):
                self.assertEqual(ensure_conversation(late, workspace_id, conversation_id).conversation_id, conversation_id)
                self.assertEqual(ensure_workspace(late, workspace_id).workspace_id, workspace_id)
            late.commit()

    def test_a_workspace_created_meanwhile_is_reused(self) -> None:
        self._race(f"sqlite:///{tempfile.mkdtemp()}/race.db")

    @unittest.skipUnless(os.environ.get("TEST_POSTGRES_URL"), "set TEST_POSTGRES_URL to run against a real PostgreSQL")
    def test_a_workspace_created_meanwhile_is_reused_on_postgres(self) -> None:
        from app.adapters.persistence.orm_models import Base

        Base.metadata.create_all(create_db_engine(os.environ["TEST_POSTGRES_URL"]))
        self._race(os.environ["TEST_POSTGRES_URL"])


if __name__ == "__main__":
    unittest.main()


class TestMasterKeyAtStartup(unittest.TestCase):
    def test_invalid_master_key_fails_startup(self) -> None:
        import tempfile

        from app.api.main import create_app
        from app.bootstrap.container import build_container
        from app.domain.errors import SecurityPolicyError

        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"APP_MASTER_KEY": "not-a-fernet-key"}):
            with self.assertRaises(SecurityPolicyError):
                create_app(build_container(artifact_root=td))
