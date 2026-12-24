import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any
from unittest.mock import patch

import yaml
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.bootstrap.container import build_container
from app.jobs import accounts

ROOT = Path(__file__).resolve().parents[2]
HOST = "stitch.acme.test"
INTERNET = ("8.8.8.8", 5000)
EMAIL = "owner@acme.test"
PASSWORD = "a long enough passphrase"
NEW_PASSWORD = "another long passphrase"
SIGN_IN = "/api/v1/auth/sign-in"
WORKSPACE = "/api/v1/workspaces/default/snapshots"


class ComposeLoader(yaml.SafeLoader):
    pass


def _tagged(loader: yaml.SafeLoader, node: yaml.Node) -> Any:
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    return None


ComposeLoader.add_constructor("!reset", _tagged)
ComposeLoader.add_constructor("!override", _tagged)


class TestPublicHost(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, {"PUBLIC_HOST": HOST, "SIGN_IN": "required", "CORS_ALLOW_ORIGINS": f"https://{HOST}"})
        self._env.start()
        self.app = create_app(build_container(artifact_root=self._td.name))
        self.client = TestClient(self.app, client=INTERNET, base_url=f"https://{HOST}")

    def tearDown(self) -> None:
        self._env.stop()
        self._td.cleanup()

    def _account(self, action: str, password: str, email: str = EMAIL) -> str:
        said = io.StringIO()
        with (
            patch.object(accounts, "create_session_factory", return_value=self.app.state.session_factory),
            patch("sys.stdin", io.StringIO(password + "\n")),
            redirect_stdout(said),
        ):
            accounts.main([action, email])
        return said.getvalue()

    def _sign_in(self, password: str) -> int:
        return self.client.post(SIGN_IN, json={"email": EMAIL, "password": password}).status_code

    def test_the_public_name_is_served_and_any_other_is_refused(self) -> None:
        self.assertEqual(self.client.get("/api/v1/health").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/health", headers={"Host": "evil.test"}).json()["code"], "forbidden_host")
        self.assertEqual(self.client.get("/api/v1/health", headers={"X-Forwarded-Host": "evil.test"}).json()["code"], "forbidden_host")
        self.assertEqual(self.client.get(WORKSPACE).json()["code"], "sign_in_required")

    def test_a_public_name_without_sign_in_stops_the_app(self) -> None:
        with patch.dict(os.environ, {"SIGN_IN": "off"}), self.assertRaises(RuntimeError):
            create_app(build_container(artifact_root=self._td.name))

    def test_only_the_server_can_create_the_first_account(self) -> None:
        for address in (INTERNET, ("172.18.0.4", 5000)):
            visitor = TestClient(self.app, client=address, base_url=f"https://{HOST}")
            refused = visitor.post("/api/v1/auth/first-account", json={"email": EMAIL, "password": PASSWORD})
            self.assertEqual(refused.status_code, 403, address)
        self.assertIn(EMAIL, self._account("owner", PASSWORD))
        self.assertEqual(self._sign_in(PASSWORD), 200)
        self.assertEqual(self.client.get(WORKSPACE).status_code, 200)
        with self.assertRaises(SystemExit):
            self._account("owner", PASSWORD, "second@acme.test")

    def test_a_new_password_from_the_server_signs_every_session_out(self) -> None:
        self._account("owner", PASSWORD)
        self.assertEqual(self._sign_in(PASSWORD), 200)
        self._account("password", NEW_PASSWORD)
        self.assertEqual(self.client.get(WORKSPACE).status_code, 401)
        self.assertEqual(self._sign_in(PASSWORD), 401)
        self.assertEqual(self._sign_in(NEW_PASSWORD), 200)

    def test_weak_passwords_unknown_accounts_and_bad_emails_change_nothing(self) -> None:
        for action, password, email in (("owner", "short", EMAIL), ("password", PASSWORD, EMAIL), ("owner", PASSWORD, "not an email")):
            with self.subTest(action=action, email=email), self.assertRaises(SystemExit):
                self._account(action, password, email)
        self.assertEqual(self.app.state.repo_accounts.user_count(), 0)


class TestProductionCompose(unittest.TestCase):
    def setUp(self) -> None:
        text = (ROOT / "docker-compose.production.yml").read_text(encoding="utf-8")
        self.services = yaml.load(text, Loader=ComposeLoader)["services"]
        self.base = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]

    def test_every_service_that_publishes_a_port_is_closed_or_the_edge(self) -> None:
        for name, service in self.base.items():
            local_only = all(str(port).startswith("127.0.0.1:") for port in service.get("ports", []))
            self.assertTrue(local_only, name)
        self.assertEqual([name for name, service in self.services.items() if service.get("ports")], ["edge"])
        for name in ("api", "web"):
            self.assertIn("ports", self.services[name])

    def test_every_lasting_service_restarts_and_the_database_has_no_way_out(self) -> None:
        for name in self.base.keys() - {"migrate"}:
            self.assertEqual(self.services[name]["restart"], "unless-stopped", name)
        for name in ("postgres", "redis"):
            self.assertEqual(self.services[name]["networks"], ["data"])


if __name__ == "__main__":
    unittest.main()
