import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.adapters.persistence.crypto import CredentialCipher
from app.api.main import create_app, is_public_client, validate_loopback_bind
from app.api.serve import bind_address
from app.bootstrap.container import build_container
from app.domain.errors import SecurityPolicyError


class TestApiAndInfra(unittest.TestCase):
    def test_loopback_bind_rejects_public_host(self) -> None:
        validate_loopback_bind("127.0.0.1")
        with self.assertRaises(SecurityPolicyError):
            validate_loopback_bind("0.0.0.0")

    def test_the_launcher_enforces_the_loopback_bind(self) -> None:
        cases = [
            ({}, ("127.0.0.1", 8000)),
            ({"API_HOST": "localhost", "API_PORT": "9000"}, ("localhost", 9000)),
            ({"API_HOST": "0.0.0.0", "API_PUBLISHED_ON_LOOPBACK": "1"}, ("0.0.0.0", 8000)),
        ]
        for env, expected in cases:
            with self.subTest(env=env), patch.dict(os.environ, env, clear=False):
                for name in {"API_HOST", "API_PORT", "API_PUBLISHED_ON_LOOPBACK"} - env.keys():
                    os.environ.pop(name, None)
                self.assertEqual(bind_address(), expected)
        for env in ({"API_HOST": "0.0.0.0"}, {"API_HOST": "192.168.1.20", "API_PUBLISHED_ON_LOOPBACK": "1"}):
            with self.subTest(env=env), patch.dict(os.environ, {"API_PUBLISHED_ON_LOOPBACK": "", **env}), self.assertRaises(SystemExit):
                bind_address()

    def test_requests_from_internet_addresses_are_refused(self) -> None:
        self.assertTrue(is_public_client("8.8.8.8"))
        self.assertTrue(is_public_client("::ffff:8.8.8.8"))
        for private in ("127.0.0.1", "::1", "172.18.0.4", "192.168.1.9", "10.0.0.2", "fd00::1", "testclient", None):
            self.assertFalse(is_public_client(private), private)
        with tempfile.TemporaryDirectory() as td:
            app = create_app(build_container(artifact_root=td))
            outside = TestClient(app, client=("8.8.8.8", 5000)).get("/api/v1/health", headers={"Host": "localhost"})
            self.assertEqual(outside.status_code, 403)
            self.assertEqual(outside.json()["code"], "forbidden_client")
            self.assertEqual(TestClient(app, client=("172.18.0.4", 5000)).get("/api/v1/health").status_code, 200)
            with patch.dict(os.environ, {"ALLOW_PUBLIC_CLIENTS": "1"}):
                opened = create_app(build_container(artifact_root=td))
            self.assertEqual(TestClient(opened, client=("8.8.8.8", 5000)).get("/api/v1/health").status_code, 200)

    def test_a_proxy_hop_cannot_carry_a_foreign_host_past_the_host_check(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            client = TestClient(create_app(build_container(artifact_root=td)), client=("172.18.0.5", 5000))
            self.assertEqual(client.get("/api/v1/health", headers={"Host": "[::1]:8000"}).status_code, 200)
            for forwarded in (None, "localhost:8080", "127.0.0.1:3000"):
                headers = {"Host": "api:8000", **({"X-Forwarded-Host": forwarded} if forwarded else {})}
                self.assertEqual(client.get("/api/v1/health", headers=headers).status_code, 200, forwarded)
            for headers in (
                {"Host": "evil.example:3000"},
                {"Host": "api:8000", "X-Forwarded-Host": "evil.example:3000"},
                {"Host": "api:8000", "X-Forwarded-Host": "localhost, evil.example"},
                {"Host": "[::1"},
                {"Host": "[::2]:8000"},
            ):
                refused = client.get("/api/v1/workspaces/default/runs", headers=headers)
                self.assertEqual(refused.status_code, 403, headers)
                self.assertEqual(refused.json()["code"], "forbidden_host")

    def test_fastapi_health_providers_and_run_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            container = build_container(artifact_root=td)
            app = create_app(container)
            with TestClient(app) as client:
                r_health = client.get("/api/v1/health")
                self.assertEqual(r_health.status_code, 200)
                body = r_health.json()
                for family in (
                    "uploaded_file",
                    "uploaded_sqlite",
                    "uploaded_duckdb",
                    "remote_file",
                    "postgresql",
                    "mysql",
                    "google_sheets",
                    "rest_json",
                    "airtable",
                    "bigquery",
                ):
                    self.assertIn(family, body["connectors"])
                self.assertEqual(len(body["providers"]), 7)

                r_prov = client.get("/api/v1/workspaces/ws1/providers")
                self.assertEqual(r_prov.status_code, 200)
                self.assertEqual(len(r_prov.json()["providers"]), 7)

                r1 = client.post(
                    "/api/v1/workspaces/ws1/runs",
                    headers={"Idempotency-Key": "idem-1"},
                    json={"question": "Reconcile INR orders", "mode": "quick"},
                )
                self.assertEqual(r1.status_code, 202)
                run_id = r1.json()["run_id"]

                r2 = client.post(
                    "/api/v1/workspaces/ws1/runs",
                    headers={"Idempotency-Key": "idem-1"},
                    json={"question": "Reconcile INR orders", "mode": "quick"},
                )
                self.assertEqual(r2.json()["run_id"], run_id)

                r3 = client.post(
                    "/api/v1/workspaces/ws1/runs",
                    headers={"Idempotency-Key": "idem-1"},
                    json={"question": "Different question", "mode": "deep"},
                )
                self.assertEqual(r3.status_code, 409)

                r_sse = client.get(f"/api/v1/workspaces/ws1/runs/{run_id}/events?after=0")
                self.assertEqual(r_sse.status_code, 200)
                self.assertIn("run.status", r_sse.text)

    def test_large_responses_are_gzipped_but_the_live_run_stream_is_not(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with TestClient(create_app(build_container(artifact_root=td))) as client:
                providers = client.get("/api/v1/workspaces/ws1/providers", headers={"Accept-Encoding": "gzip"})
                self.assertEqual(providers.headers.get("content-encoding"), "gzip")
                self.assertEqual(len(providers.json()["providers"]), 7)
                run_id = client.post("/api/v1/workspaces/ws1/runs", json={"question": "Total orders", "mode": "quick"}).json()["run_id"]
                stream = client.get(f"/api/v1/workspaces/ws1/runs/{run_id}/events?after=0", headers={"Accept-Encoding": "gzip"})
                self.assertTrue(stream.headers["content-type"].startswith("text/event-stream"))
                self.assertIsNone(stream.headers.get("content-encoding"))
                self.assertIn("no-transform", stream.headers["cache-control"])
                self.assertIn("run.status", stream.text)

    def test_credential_cipher_requires_master_key(self) -> None:
        with self.assertRaises(SecurityPolicyError):
            CredentialCipher(master_key="")
        key = Fernet.generate_key().decode("utf-8")
        cipher = CredentialCipher(master_key=key)
        enc = cipher.encrypt("secret-api-key")
        self.assertNotIn("secret-api-key", enc)
        self.assertEqual(cipher.decrypt(enc), "secret-api-key")

    def test_cors_rejects_arbitrary_local_ports_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            app = create_app(build_container(artifact_root=td))
            with TestClient(app) as client:
                allowed = client.get("/api/v1/health", headers={"Origin": "http://127.0.0.1:3000"})
                self.assertEqual(allowed.headers.get("access-control-allow-origin"), "http://127.0.0.1:3000")
                rejected = client.get("/api/v1/health", headers={"Origin": "http://127.0.0.1:9999"})
                self.assertIsNone(rejected.headers.get("access-control-allow-origin"))


if __name__ == "__main__":
    unittest.main()
