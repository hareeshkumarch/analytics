import asyncio
import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.access import needed_role
from app.api.main import create_app
from app.application.services.run_access import RunActor, run_is_read_only
from app.bootstrap.container import build_container
from app.domain.roles import Role, allows
from app.jobs import runner
from tests.support import hold_runs_in_queue

OWNER = {"email": "owner@example.com", "password": "a long enough passphrase"}
EDITOR = {"email": "editor@example.com", "password": "another long passphrase"}
VIEWER = {"email": "viewer@example.com", "password": "a third long passphrase"}
BASE = "/api/v1/workspaces/default"


class TestRolePolicy(unittest.TestCase):
    def test_each_kind_of_request_needs_the_least_role_that_can_do_it(self) -> None:
        cases = {
            ("GET", "/settings"): Role.VIEWER,
            ("POST", "/runs"): Role.VIEWER,
            ("POST", "/runs/run_1/clarify"): Role.VIEWER,
            ("POST", "/runs/run_1/cancel"): Role.VIEWER,
            ("POST", "/exports"): Role.VIEWER,
            ("POST", "/cards/card_1/execute"): Role.VIEWER,
            ("POST", "/pins/refresh"): Role.VIEWER,
            ("DELETE", "/runs/run_1"): Role.EDITOR,
            ("POST", "/uploads"): Role.EDITOR,
            ("PATCH", "/dashboards/d1"): Role.EDITOR,
            ("POST", "/pins"): Role.EDITOR,
            ("PUT", "/settings"): Role.OWNER,
            ("PUT", "/routing"): Role.OWNER,
            ("POST", "/providers/openai/test"): Role.OWNER,
            ("DELETE", "/members/usr_1"): Role.OWNER,
        }
        for (method, rest), role in cases.items():
            self.assertEqual(needed_role(method, rest), role, (method, rest))

    def test_a_higher_role_can_do_what_a_lower_one_can(self) -> None:
        self.assertTrue(allows(Role.OWNER, Role.EDITOR))
        self.assertTrue(allows(Role.EDITOR, Role.VIEWER))
        self.assertFalse(allows(Role.VIEWER, Role.EDITOR))
        self.assertFalse(allows(Role.EDITOR, Role.OWNER))

    def test_a_role_change_cannot_expand_a_queued_runs_permissions(self) -> None:
        for original, current in ((Role.VIEWER, Role.OWNER), (Role.EDITOR, Role.VIEWER)):
            actor = RunActor("member", original)
            self.assertTrue(run_is_read_only(actor.context(), "default", lambda *_: current))


class TestWorkspaceRoles(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, {"SIGN_IN": "required"})
        self._env.start()
        self.client = TestClient(create_app(build_container(artifact_root=self._td.name)))
        self.assertEqual(self.client.post("/api/v1/auth/first-account", json=OWNER).status_code, 201)

    def tearDown(self) -> None:
        self._env.stop()
        self._td.cleanup()

    def add(self, person: dict[str, str], role: str, with_password: bool = True) -> dict:
        body = {"email": person["email"], "role": role, **({"password": person["password"]} if with_password else {})}
        return self.client.post(f"{BASE}/members", json=body).json()

    def as_person(self, person: dict[str, str]) -> None:
        self.client.post("/api/v1/auth/sign-out")
        self.assertEqual(self.client.post("/api/v1/auth/sign-in", json=person).status_code, 200)

    def test_an_owner_adds_people_and_each_signs_in_with_their_role(self) -> None:
        self.assertEqual(self.add(EDITOR, "editor")["role"], "editor")
        self.assertEqual(self.add(VIEWER, "viewer")["role"], "viewer")
        listed = self.client.get(f"{BASE}/members").json()
        self.assertEqual([(m["email"], m["role"]) for m in listed["members"]], [("owner@example.com", "owner"), ("editor@example.com", "editor"), ("viewer@example.com", "viewer")])
        self.assertEqual(listed["you"], listed["members"][0]["user_id"])
        self.as_person(VIEWER)
        status = self.client.get("/api/v1/auth/status").json()
        self.assertEqual(status["user"]["roles"], {"default": "viewer"})

    def test_adding_is_refused_with_a_reason(self) -> None:
        no_password = self.client.post(f"{BASE}/members", json={"email": EDITOR["email"], "role": "editor"})
        self.assertEqual(no_password.status_code, 422)
        self.add(EDITOR, "editor")
        self.assertEqual(self.client.post(f"{BASE}/members", json={"email": EDITOR["email"], "role": "viewer"}).status_code, 409)
        self.assertEqual(self.client.post(f"{BASE}/members", json={**EDITOR, "role": "viewer"}).status_code, 409)
        self.assertEqual(self.client.post(f"{BASE}/members", json={**VIEWER, "role": "admin"}).status_code, 422)
        self.assertEqual(self.client.post(f"{BASE}/members", json={**VIEWER, "role": "viewer", "password": "short"}).status_code, 422)

    def test_someone_with_an_account_comes_back_without_a_new_password(self) -> None:
        editor_id = self.add(EDITOR, "editor")["user_id"]
        self.client.delete(f"{BASE}/members/{editor_id}")
        back = self.client.post(f"{BASE}/members", json={"email": EDITOR["email"], "role": "viewer"})
        self.assertEqual(back.status_code, 201, back.text)
        self.assertEqual((back.json()["user_id"], back.json()["role"]), (editor_id, "viewer"))
        self.as_person(EDITOR)
        self.assertEqual(self.client.get(f"{BASE}/snapshots").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/workspaces/second/snapshots").json()["code"], "forbidden_workspace")

    def test_a_viewer_reads_and_asks_but_changes_nothing(self) -> None:
        self.client.post(f"{BASE}/samples/inr_acceptance/import")
        self.add(VIEWER, "viewer")
        self.as_person(VIEWER)
        self.assertEqual(self.client.get(f"{BASE}/snapshots").status_code, 200)
        refused = self.client.put(f"{BASE}/settings", json={"business_timezone": "UTC"})
        self.assertEqual(refused.status_code, 403)
        self.assertEqual(refused.json()["code"], "forbidden_role")
        self.assertEqual(self.client.post(f"{BASE}/samples/inr_acceptance/import").status_code, 403)
        self.assertEqual(self.client.post(f"{BASE}/members", json={**EDITOR, "role": "viewer"}).status_code, 403)
        self.assertEqual(self.client.put("/api/v1/ops/switches/runs", json={"paused": True, "reason": "test"}).status_code, 403)
        asked = self.client.post(f"{BASE}/runs", json={"question": "What is total revenue?", "mode": "quick"})
        self.assertEqual(asked.status_code, 202, asked.text)
        state = self.client.app.state.repo_runs.get_orchestration_state(asked.json()["run_id"])
        self.assertTrue(state["read_only"])

    def test_an_owners_question_may_keep_notes_and_edit_dashboards(self) -> None:
        self.client.post(f"{BASE}/samples/inr_acceptance/import")
        asked = self.client.post(f"{BASE}/runs", json={"question": "What is total revenue?", "mode": "quick"})
        self.assertEqual(asked.status_code, 202, asked.text)
        self.assertNotIn("read_only", self.client.app.state.repo_runs.get_orchestration_state(asked.json()["run_id"]))

    def test_idempotency_belongs_to_the_authenticated_member(self) -> None:
        hold_runs_in_queue(self.client.app)
        viewer = self.add(VIEWER, "viewer")

        def submit() -> str:
            response = self.client.post(
                f"{BASE}/runs", json={"question": "Sales?"}, headers={"Idempotency-Key": "same"}
            )
            return response.json()["run_id"]

        owner_run = submit()
        self.as_person(VIEWER)
        viewer_run = submit()
        self.assertNotEqual(viewer_run, owner_run)
        self.assertEqual(submit(), viewer_run)
        state = self.client.app.state.repo_runs.get_orchestration_state(viewer_run)
        self.assertEqual(state["actor_id"], viewer["user_id"])
        self.assertTrue(state["read_only"])
        self.assertNotIn(viewer["user_id"], self.client.get(f"{BASE}/runs/{viewer_run}").text)

    def test_removed_member_cannot_start_queued_work(self) -> None:
        app = self.client.app
        execute = app.state.api_context.execute_run_record
        hold_runs_in_queue(app)
        self.client.post(f"{BASE}/samples/inr_acceptance/import")
        member_id = self.add(EDITOR, "editor")["user_id"]
        self.as_person(EDITOR)
        inline, worker = [
            self.client.post(f"{BASE}/runs", json={"question": "Sales?"}).json()["run_id"]
            for _ in ("inline", "worker")
        ]
        self.as_person(OWNER)
        self.assertEqual(self.client.delete(f"{BASE}/members/{member_id}").status_code, 204)
        with (
            patch.object(runner, "get_worker_session_factory", return_value=app.state.session_factory),
            patch("app.application.services.run_datasets.RunDatasets.load") as load,
        ):
            asyncio.run(execute(app.state.runs[inline]))
            runner.execute_persisted_run(worker)
            load.assert_not_called()
        for run_id in (inline, worker):
            result = self.client.get(f"{BASE}/runs/{run_id}").json()
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["error_code"], "request_rejected")
            self.assertIn("workspace access", result["error"])

    def test_an_editor_changes_data_but_not_settings(self) -> None:
        self.add(EDITOR, "editor")
        self.as_person(EDITOR)
        self.assertEqual(self.client.post(f"{BASE}/samples/inr_acceptance/import").status_code, 201)
        refused = self.client.put(f"{BASE}/settings", json={"business_timezone": "UTC"})
        self.assertEqual(refused.status_code, 403)
        self.assertIn("needs an owner", refused.json()["message"])

    def test_a_workspace_always_keeps_an_owner(self) -> None:
        owner_id = self.client.get(f"{BASE}/members").json()["you"]
        self.assertEqual(self.client.patch(f"{BASE}/members/{owner_id}", json={"role": "editor"}).status_code, 409)
        self.assertEqual(self.client.delete(f"{BASE}/members/{owner_id}").status_code, 409)
        editor_id = self.add(EDITOR, "editor")["user_id"]
        self.assertEqual(self.client.patch(f"{BASE}/members/{editor_id}", json={"role": "owner"}).json()["role"], "owner")
        self.assertEqual(self.client.patch(f"{BASE}/members/{owner_id}", json={"role": "viewer"}).json()["role"], "viewer")
        self.assertEqual(self.client.put(f"{BASE}/settings", json={"business_timezone": "UTC"}).status_code, 403)
        self.assertEqual(self.client.delete(f"{BASE}/members/usr_missing").status_code, 403)

    def test_a_removed_person_can_no_longer_open_the_workspace(self) -> None:
        viewer_id = self.add(VIEWER, "viewer")["user_id"]
        self.assertEqual(self.client.delete(f"{BASE}/members/{viewer_id}").status_code, 204)
        self.assertEqual(self.client.delete(f"{BASE}/members/{viewer_id}").status_code, 404)
        self.as_person(VIEWER)
        self.assertEqual(self.client.get(f"{BASE}/snapshots").json()["code"], "forbidden_workspace")


if __name__ == "__main__":
    unittest.main()
