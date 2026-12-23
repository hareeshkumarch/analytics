import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.main import create_app
from app.api.routes.auth import FAILED_SIGN_INS_ALLOWED, SESSION_COOKIE
from app.application.services.passwords import hash_password, password_matches, password_problem
from app.bootstrap.container import build_container

OWNER = {"email": "Owner@Example.com", "password": "a long enough passphrase"}
WORKSPACE = "/api/v1/workspaces/default/snapshots"


class TestPasswords(unittest.TestCase):
    def test_a_password_is_stored_salted_and_checked_in_code(self) -> None:
        stored = hash_password(OWNER["password"])
        self.assertTrue(stored.startswith("scrypt$"))
        self.assertNotEqual(stored, hash_password(OWNER["password"]))
        self.assertTrue(password_matches(OWNER["password"], stored))
        self.assertFalse(password_matches("a different passphrase", stored))
        self.assertFalse(password_matches(OWNER["password"], "scrypt$x$8$1$AA==$AA=="))
        self.assertIsNotNone(password_problem("short"))
        self.assertIsNotNone(password_problem(" padded passphrase "))
        self.assertIsNone(password_problem(OWNER["password"]))


class SignInCase(unittest.TestCase):
    mode = "required"

    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        with patch.dict(os.environ, {"SIGN_IN": self.mode}):
            self.client = TestClient(create_app(build_container(artifact_root=self._td.name)))

    def tearDown(self) -> None:
        self._td.cleanup()

    def status(self) -> dict:
        with patch.dict(os.environ, {"SIGN_IN": self.mode}):
            return self.client.get("/api/v1/auth/status").json()


class TestSignInRequired(SignInCase):
    def test_nothing_opens_until_the_first_account_signs_in(self) -> None:
        self.assertEqual(self.client.get(WORKSPACE).json()["code"], "sign_in_required")
        self.assertEqual(self.client.get("/api/v1/health").status_code, 200)
        self.assertEqual(self.status(), {"sign_in_required": True, "needs_first_account": True, "user": None})
        made = self.client.post("/api/v1/auth/first-account", json=OWNER)
        self.assertEqual(made.status_code, 201, made.text)
        self.assertEqual(made.json()["user"]["email"], "owner@example.com")
        cookie = made.headers["set-cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("samesite=lax", cookie.casefold())
        self.assertEqual(self.client.get(WORKSPACE).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/workspaces/other/snapshots").json()["code"], "forbidden_workspace")
        self.assertEqual(self.client.post("/api/v1/auth/first-account", json={**OWNER, "email": "second@example.com"}).status_code, 409)

    def test_signing_out_ends_the_session_and_signing_in_starts_one(self) -> None:
        self.client.post("/api/v1/auth/first-account", json=OWNER)
        self.assertEqual(self.client.post("/api/v1/auth/sign-out").status_code, 204)
        self.assertEqual(self.client.get(WORKSPACE).status_code, 401)
        self.client.cookies.set(SESSION_COOKIE, "made-up")
        self.assertEqual(self.client.get(WORKSPACE).status_code, 401)
        signed = self.client.post("/api/v1/auth/sign-in", json={**OWNER, "email": " owner@EXAMPLE.com "})
        self.assertEqual(signed.status_code, 200, signed.text)
        self.assertEqual(signed.json()["user"]["workspaces"], ["default"])
        self.assertEqual(self.client.get(WORKSPACE).status_code, 200)
        self.assertEqual(self.status()["user"]["email"], "owner@example.com")

    def test_wrong_passwords_are_refused_then_slowed(self) -> None:
        self.client.post("/api/v1/auth/first-account", json=OWNER)
        self.client.post("/api/v1/auth/sign-out")
        wrong = {**OWNER, "password": "not the right passphrase"}
        answers = [self.client.post("/api/v1/auth/sign-in", json=wrong).status_code for _ in range(FAILED_SIGN_INS_ALLOWED)]
        self.assertEqual(answers, [401] * FAILED_SIGN_INS_ALLOWED)
        self.assertEqual(self.client.post("/api/v1/auth/sign-in", json=OWNER).status_code, 429)
        self.assertEqual(self.client.post("/api/v1/auth/sign-in", json={**OWNER, "email": "nobody@example.com"}).status_code, 429)

    def test_bad_input_is_refused_before_any_account_is_made(self) -> None:
        self.assertEqual(self.client.post("/api/v1/auth/first-account", json={**OWNER, "email": "not-an-email"}).status_code, 422)
        self.assertEqual(self.client.post("/api/v1/auth/first-account", json={**OWNER, "password": "short"}).status_code, 422)
        self.assertTrue(self.status()["needs_first_account"])


class TestSignInOff(SignInCase):
    mode = "off"

    def test_the_local_app_opens_without_an_account(self) -> None:
        self.assertEqual(self.client.get(WORKSPACE).status_code, 200)
        self.assertFalse(self.status()["sign_in_required"])
