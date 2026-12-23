import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy.exc import SQLAlchemyError

from app.api.context import ApiContext
from app.api.responses import MemberOut, MembersOut
from app.api.routes.auth import email_of, session_hash
from app.api.schemas import AddMemberRequest, ChangeRoleRequest
from app.application.runtime_settings import sign_in_required
from app.application.services.passwords import hash_password, password_problem

ADD_REFUSALS = {
    "needs_password": (422, "No account uses this email yet. Set a first password for them to sign in with."),
    "has_account": (409, "This email already has an account, so leave the password empty; they keep their own."),
    "already_member": (409, "This person is already in the workspace. Change their role instead."),
}
CHANGE_REFUSALS = {
    "not_member": (404, "This person is not in the workspace."),
    "last_owner": (409, "A workspace needs at least one owner. Make someone else an owner first."),
}


def register(ctx: ApiContext) -> APIRouter:
    router = APIRouter()
    app = ctx.app
    path = "/api/v1/workspaces/{workspace_id}/members"

    def _refusal(outcome: str, refusals: dict[str, tuple[int, str]]) -> HTTPException:
        status, message = refusals[outcome]
        return HTTPException(status_code=status, detail=message)

    def _listing(workspace_id: str, request: Request) -> dict[str, Any]:
        token = session_hash(request)
        user = app.state.repo_accounts.session_user(token) if token else None
        return {"members": app.state.repo_accounts.members(workspace_id), "you": user["user_id"] if user else None, "sign_in_required": sign_in_required()}

    @router.get(path, response_model=MembersOut)
    async def list_members(workspace_id: str, request: Request) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(_listing, workspace_id, request)
        except SQLAlchemyError as exc:
            raise ctx.db_unavailable("list who belongs to the workspace") from exc

    @router.post(path, response_model=MemberOut, status_code=201)
    async def add_member(workspace_id: str, payload: AddMemberRequest) -> dict[str, Any]:
        email = email_of(payload.email)
        hashed = None
        if payload.password is not None:
            problem = password_problem(payload.password)
            if problem:
                raise HTTPException(status_code=422, detail=problem)
            hashed = await asyncio.to_thread(hash_password, payload.password)
        try:
            added = await asyncio.to_thread(app.state.repo_accounts.add_member, workspace_id, email, payload.role, hashed)
        except SQLAlchemyError as exc:
            raise ctx.db_unavailable("add this person") from exc
        if isinstance(added, str):
            raise _refusal(added, ADD_REFUSALS)
        return added

    @router.patch(f"{path}/{{user_id}}", response_model=MemberOut)
    async def change_role(workspace_id: str, user_id: str, payload: ChangeRoleRequest) -> dict[str, Any]:
        try:
            outcome = await asyncio.to_thread(app.state.repo_accounts.change_role, workspace_id, user_id, payload.role)
            members = await asyncio.to_thread(app.state.repo_accounts.members, workspace_id)
        except SQLAlchemyError as exc:
            raise ctx.db_unavailable("change this role") from exc
        changed = next((member for member in members if member["user_id"] == user_id), None)
        if outcome != "changed" or changed is None:
            raise _refusal(outcome if outcome != "changed" else "not_member", CHANGE_REFUSALS)
        return changed

    @router.delete(f"{path}/{{user_id}}", status_code=204)
    async def remove_member(workspace_id: str, user_id: str) -> Response:
        try:
            outcome = await asyncio.to_thread(app.state.repo_accounts.remove_member, workspace_id, user_id)
        except SQLAlchemyError as exc:
            raise ctx.db_unavailable("remove this person") from exc
        if outcome != "removed":
            raise _refusal(outcome, CHANGE_REFUSALS)
        return Response(status_code=204)

    return router
