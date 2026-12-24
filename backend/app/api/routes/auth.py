import asyncio
import time
from collections import defaultdict, deque
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy.exc import SQLAlchemyError

from app.api.context import ApiContext
from app.api.network import is_public_client
from app.api.responses import SignInStatusOut
from app.api.schemas import SignInRequest
from app.application.runtime_settings import public_host, sign_in_required
from app.application.services.passwords import hash_password, password_matches, password_problem, session_token, token_digest
from app.domain.roles import Role

SESSION_COOKIE = "stitch_session"
SESSION_LIFETIME = timedelta(days=14)
FAILED_SIGN_INS_ALLOWED = 5
FAILED_SIGN_IN_WINDOW_SECONDS = 15 * 60
FIRST_WORKSPACE = "default"
DECOY_HASH = hash_password("a password that no account has")


def email_of(text: str) -> str:
    email = text.strip().casefold()
    name, at, domain = email.partition("@")
    if not (name and at and "." in domain.strip(".") and "@" not in domain and " " not in email):
        raise HTTPException(status_code=422, detail="Enter an email address such as you@example.com.")
    return email


class FailedSignIns:
    def __init__(self) -> None:
        self._times: dict[str, deque[float]] = defaultdict(deque)

    def _recent(self, key: str) -> deque[float]:
        times = self._times[key]
        while times and times[0] < time.monotonic() - FAILED_SIGN_IN_WINDOW_SECONDS:
            times.popleft()
        return times

    def blocked(self, *keys: str) -> bool:
        return any(len(self._recent(key)) >= FAILED_SIGN_INS_ALLOWED for key in keys)

    def add(self, *keys: str) -> None:
        for key in keys:
            self._recent(key).append(time.monotonic())

    def clear(self, *keys: str) -> None:
        for key in keys:
            self._times.pop(key, None)


def signed_in(user: dict[str, Any], roles: dict[str, str]) -> dict[str, Any]:
    return {**user, "workspaces": sorted(roles), "roles": roles}


def session_hash(request: Request) -> str | None:
    token = request.cookies.get(SESSION_COOKIE)
    return token_digest(token) if token else None


def register(ctx: ApiContext) -> APIRouter:
    router = APIRouter()
    app = ctx.app
    failures = FailedSignIns()

    def _keep_signed_in(request: Request, response: Response, user: dict[str, Any]) -> None:
        token = session_token()
        app.state.repo_accounts.start_session(user["user_id"], token_digest(token), SESSION_LIFETIME)
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=int(SESSION_LIFETIME.total_seconds()),
            httponly=True,
            secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https",
            samesite="lax",
            path="/",
        )

    def _status(request: Request) -> dict[str, Any]:
        accounts = app.state.repo_accounts
        token = session_hash(request)
        user = accounts.session_user(token) if token else None
        return {
            "sign_in_required": sign_in_required(),
            "needs_first_account": accounts.user_count() == 0,
            "user": signed_in(user, accounts.roles(user["user_id"])) if user else None,
        }

    @router.get("/api/v1/auth/status", response_model=SignInStatusOut, response_model_exclude_unset=True)
    async def sign_in_status(request: Request) -> dict[str, Any]:
        try:
            return await asyncio.to_thread(_status, request)
        except SQLAlchemyError as exc:
            raise ctx.db_unavailable("check who is signed in") from exc

    @router.post("/api/v1/auth/first-account", response_model=SignInStatusOut, status_code=201)
    async def create_first_account(payload: SignInRequest, request: Request, response: Response) -> dict[str, Any]:
        if public_host() is not None:
            raise HTTPException(status_code=403, detail="Create the first account on the server: ./stitch owner you@example.com")
        if request.client is not None and is_public_client(request.client.host):
            raise HTTPException(status_code=403, detail="Create the first account from the machine or private network the app runs on.")
        email = email_of(payload.email)
        problem = password_problem(payload.password)
        if problem:
            raise HTTPException(status_code=422, detail=problem)
        hashed = await asyncio.to_thread(hash_password, payload.password)
        user = await asyncio.to_thread(app.state.repo_accounts.create_first_owner, email, hashed, FIRST_WORKSPACE)
        if user is None:
            raise HTTPException(status_code=409, detail="This app already has an account. Sign in instead.")
        await asyncio.to_thread(_keep_signed_in, request, response, user)
        return {"sign_in_required": sign_in_required(), "needs_first_account": False, "user": signed_in(user, {FIRST_WORKSPACE: Role.OWNER.value})}

    @router.post("/api/v1/auth/sign-in", response_model=SignInStatusOut)
    async def sign_in(payload: SignInRequest, request: Request, response: Response) -> dict[str, Any]:
        email = email_of(payload.email)
        keys = (f"email:{email}", f"client:{request.client.host if request.client else ''}")
        if failures.blocked(*keys):
            raise HTTPException(status_code=429, detail="Too many tries. Wait 15 minutes, then sign in again.")
        found = await asyncio.to_thread(app.state.repo_accounts.credentials, email)
        matches = await asyncio.to_thread(password_matches, payload.password, found[1] if found else DECOY_HASH)
        if not found or not matches:
            failures.add(*keys)
            raise HTTPException(status_code=401, detail="That email and password don't match an account.")
        failures.clear(*keys)
        user = found[0]
        await asyncio.to_thread(_keep_signed_in, request, response, user)
        roles = await asyncio.to_thread(app.state.repo_accounts.roles, user["user_id"])
        return {"sign_in_required": sign_in_required(), "needs_first_account": False, "user": signed_in(user, roles)}

    @router.post("/api/v1/auth/sign-out", status_code=204)
    async def sign_out(request: Request, response: Response) -> Response:
        token = session_hash(request)
        if token:
            await asyncio.to_thread(app.state.repo_accounts.end_session, token)
        response.delete_cookie(SESSION_COOKIE, path="/")
        response.status_code = 204
        return response

    return router
