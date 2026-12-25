import asyncio
import logging
import os
import threading
import time
import uuid
from urllib.parse import urlsplit
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.persistence.crypto import CredentialCipher
from app.adapters.persistence.database import create_session_factory
from app.adapters.persistence.repositories.accounts import PgAccountRepository
from app.adapters.persistence.repositories.artifacts import PgArtifactRepository
from app.adapters.persistence.repositories.budgets import PgBudgetLedger, PgWorkspaceQuota
from app.adapters.persistence.repositories.cards import PgCardRepository
from app.adapters.persistence.repositories.credentials import PgCredentialRepository
from app.adapters.persistence.repositories.dashboards import PgDashboardRepository
from app.adapters.persistence.repositories.ops import PgOpsMetrics, PgOpsSwitches
from app.adapters.persistence.repositories.pins import PgPinRepository
from app.adapters.persistence.repositories.routing import PgRoutingRepository
from app.adapters.persistence.repositories.runs import PgEventLog, PgEvidenceRepository, PgRunRepository
from app.adapters.persistence.repositories.snapshots import PgSnapshotRepository
from app.adapters.persistence.repositories.tasks import PgTaskRepository
from app.adapters.persistence.repositories.tool_executions import PgToolExecutionLedger
from app.adapters.persistence.repositories.workspace_settings import PgWorkspaceSettings
from app.application.services.ops_controls import OpsSwitches
from app.application.services.run_access import RunActor
from app.bootstrap.tracing import instrument_app
from app.bootstrap.logging_setup import clean_request_id, configure_logging, request_id_var
from app.bootstrap.container import AppContainer, build_container
from app.domain.errors import (
    DomainError,
    SecurityPolicyError,
)
from app.domain.limits import (
    DEFAULT_GLOBAL_LIMITS,
)
from app.domain.providers import ProviderId

from app.api.bounded_store import BoundedRunStore
from app.api.card_service import CardService, CardWarmer
from app.api.dashboard_changes import PgChangeListener
from app.api.network import is_public_client
from app.application.runtime_settings import public_host, sign_in_required
from app.api.context import ApiContext, persistence_error
from app.api import run_service
from app.api.support import (
    EXECUTING_RUN_STATUSES,
    MAX_CACHED_ANSWERS,
    MAX_CACHED_EVENT_LOGS,
    MAX_CACHED_RUNS,
    MAX_RUN_LOCKS,
    all_workspaces_daily_quota,
)
from app.api.routes import auth, cards, connectors, dashboards, exports, live, members, pins, runs, settings, snapshots, system, usage
from app.api.access import needed_role
from app.api.routes.auth import session_hash
from app.domain.roles import ROLE_DUTIES, Role, allows

ALLOWED_LOCAL_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testserver", "api", "edge"})


def _host_name(header: str) -> str:
    text = header.strip()
    if not text:
        return ""
    try:
        return urlsplit(f"//{text}").hostname or text
    except ValueError:
        return text
DEFAULT_CORS_ORIGINS = "http://127.0.0.1:3000,http://localhost:3000,http://127.0.0.1:8080,http://localhost:8080"
STATE_CHANGING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
WORKSPACE_PATH = "/api/v1/workspaces/"
AUTH_PATH = "/api/v1/auth/"
OPEN_PATHS = frozenset({"/api/v1/health", "/api/v1/ready", "/api/v1/metrics"})
OPS_PATH = "/api/v1/ops/"
MAX_WORKSPACE_ID_CHARS = 64
logger = logging.getLogger(__name__)
access_logger = logging.getLogger("stitch.access")


def validate_loopback_bind(host: str) -> None:
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise SecurityPolicyError(
            f"Refusing to bind auth-free POC to non-loopback host {host!r}; only 127.0.0.1 is permitted."
        )


def is_foreign_origin(origin: str | None, allowed: frozenset[str]) -> bool:
    if origin is None:
        return False
    return origin.strip().rstrip("/") not in allowed


def _id_character(character: str, first: bool) -> bool:
    return character.isascii() and (character.isalnum() or (not first and character in "_.-"))


def is_workspace_id(text: str) -> bool:
    return 0 < len(text) <= MAX_WORKSPACE_ID_CHARS and all(_id_character(c, at == 0) for at, c in enumerate(text))


def workspace_in_path(path: str) -> str | None:
    return path[len(WORKSPACE_PATH) :].partition("/")[0] if path.startswith(WORKSPACE_PATH) else None


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    for start in app.state.startup_hooks:
        await start()
    try:
        yield
    finally:
        for stop in app.state.shutdown_hooks:
            await stop()


def create_app(
    container: AppContainer | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> FastAPI:
    configure_logging()
    all_workspaces_daily_quota()
    published_host = public_host()
    served_hosts = ALLOWED_LOCAL_HOSTS | {published_host} if published_host else ALLOWED_LOCAL_HOSTS
    app = FastAPI(
        title="Agentic Analytics Workspace API",
        version="0.1.0",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        lifespan=_lifespan,
    )
    app.state.startup_hooks = []
    app.state.shutdown_hooks = []
    app.state.container = container or build_container()

    sf = session_factory or create_session_factory()
    app.state.session_factory = sf
    bound_engine = sf.kw.get("bind")
    bound_dialect = getattr(bound_engine, "dialect", None)
    app.state.database_dialect = getattr(bound_dialect, "name", None)
    if getattr(bound_dialect, "name", None) == "postgresql":
        durable_budget_ledger = PgBudgetLedger(sf)
        app.state.container.budget_ledger = durable_budget_ledger
        app.state.container.routing_service.set_budget_ledger(durable_budget_ledger)
    app.state.container.tool_executions = PgToolExecutionLedger(sf)
    app.state.container.task_store = PgTaskRepository(sf)
    app.state.repo_runs = PgRunRepository(sf)
    app.state.repo_events = PgEventLog(sf)
    app.state.repo_evidence = PgEvidenceRepository(sf)
    app.state.repo_creds = PgCredentialRepository(sf)
    app.state.repo_routing = PgRoutingRepository(sf)
    app.state.repo_snapshots = PgSnapshotRepository(sf)
    app.state.repo_pins = PgPinRepository(sf)
    app.state.repo_cards = PgCardRepository(sf)
    app.state.repo_dashboards = PgDashboardRepository(sf)
    app.state.repo_quota = PgWorkspaceQuota(sf)
    app.state.repo_workspace_settings = PgWorkspaceSettings(sf)
    app.state.repo_artifacts = PgArtifactRepository(sf)
    app.state.repo_accounts = PgAccountRepository(sf)
    app.state.ops_metrics = PgOpsMetrics(sf)
    app.state.ops_switches = OpsSwitches(PgOpsSwitches(sf))
    app.state.container.routing_service.set_paused_providers(app.state.ops_switches.paused_providers)

    app.state.runs = BoundedRunStore(
        MAX_CACHED_RUNS, keep=lambda _run_id, rec: isinstance(rec, dict) and rec.get("status") in EXECUTING_RUN_STATUSES
    )
    app.state.answers = BoundedRunStore(MAX_CACHED_ANSWERS)
    app.state.events = BoundedRunStore(MAX_CACHED_EVENT_LOGS)
    app.state.evidence = {}
    app.state.event_queues = {}
    app.state.event_lock = threading.RLock()
    app.state.run_event_locks = BoundedRunStore(MAX_RUN_LOCKS)
    app.state.bg_tasks = {}
    app.state.provider_probes = {}
    app.state.active_run_semaphore = asyncio.Semaphore(DEFAULT_GLOBAL_LIMITS.max_active_root_runs)
    app.state.snapshots = {}
    app.state.semantics = {}
    app.state.undecryptable_keys = set()
    app.state.routing_policies = {}

    def _load_saved_credentials() -> None:
        c: AppContainer = app.state.container
        try:
            cipher = CredentialCipher()
        except SecurityPolicyError:
            if os.environ.get("APP_MASTER_KEY", "").strip():
                raise
            logger.warning("APP_MASTER_KEY is not set; saved provider keys were not loaded.")
            return
        try:
            creds = app.state.repo_creds.list_active_credentials()
            for cred in creds:
                pid_str = cred["provider"]
                if pid_str in ProviderId._value2member_map_:
                    pid = ProviderId(pid_str)
                    try:
                        plain = cipher.decrypt(cred["encrypted_payload"])
                        c.routing_service.set_workspace_key(str(cred["workspace_id"]), pid, plain)
                    except Exception as exc:
                        app.state.undecryptable_keys.add(f"{cred['workspace_id']}:{pid_str}")
                        logger.warning("Could not decrypt key for %s: %s", pid_str, exc)
        except Exception:
            logger.exception("Error loading saved credentials from DB")

    _load_saved_credentials()

    allowed_origins = [
        o.strip().rstrip("/") for o in os.environ.get("CORS_ALLOW_ORIGINS", DEFAULT_CORS_ORIGINS).split(",") if o.strip()
    ]
    allowed_origin_set = frozenset(allowed_origins)
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "Idempotency-Key", "Last-Event-ID", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )

    allow_public_clients = published_host is not None or os.environ.get("ALLOW_PUBLIC_CLIENTS", "").strip() == "1"

    @app.middleware("http")
    async def public_client_guard(request: Request, call_next: Any) -> Any:
        if not allow_public_clients and request.client is not None and is_public_client(request.client.host):
            return JSONResponse(
                status_code=403,
                content={"code": "forbidden_client", "message": "This API only accepts requests from this machine or its private network"},
            )
        return await call_next(request)

    @app.middleware("http")
    async def host_header_guard(request: Request, call_next: Any) -> Any:
        forwarded = [part for value in request.headers.getlist("x-forwarded-host") for part in value.split(",")]
        names = [_host_name(host) for host in (request.headers.get("host") or "", *forwarded)]
        if any(name and name not in served_hosts for name in names):
            return JSONResponse(
                status_code=403,
                content={"code": "forbidden_host", "message": "Non-local Host header rejected"},
            )
        return await call_next(request)

    @app.middleware("http")
    async def cross_site_write_guard(request: Request, call_next: Any) -> Any:
        if request.method in STATE_CHANGING_METHODS and is_foreign_origin(request.headers.get("origin"), allowed_origin_set):
            return JSONResponse(
                status_code=403,
                content={
                    "code": "forbidden_origin",
                    "message": "Changes are only accepted from the Stitch app itself",
                    "remediation": "Open the app at one of the addresses in CORS_ALLOW_ORIGINS, or add this address there.",
                },
            )
        return await call_next(request)

    require_sign_in = sign_in_required()

    @app.middleware("http")
    async def sign_in_guard(request: Request, call_next: Any) -> Any:
        path = request.scope.get("path", "")
        if not require_sign_in or not path.startswith("/api/") or path in OPEN_PATHS or path.startswith(AUTH_PATH):
            return await call_next(request)
        token = session_hash(request)
        user = await asyncio.to_thread(app.state.repo_accounts.session_user, token) if token else None
        if user is None:
            return JSONResponse(status_code=401, content={"code": "sign_in_required", "message": "Sign in to use Stitch"})
        workspace_id = workspace_in_path(path)
        if workspace_id is not None:
            role = await asyncio.to_thread(app.state.repo_accounts.role, user["user_id"], workspace_id)
            if role is None:
                return JSONResponse(status_code=403, content={"code": "forbidden_workspace", "message": "Your account can't open this workspace"})
            needed = needed_role(request.method, path[len(WORKSPACE_PATH) + len(workspace_id) :])
            if not allows(role, needed):
                return JSONResponse(
                    status_code=403,
                    content={
                        "code": "forbidden_role",
                        "message": f"As a {role.value} in this workspace you can {ROLE_DUTIES[role]}. This needs an {needed.value}."
                        if needed == Role.OWNER
                        else f"As a {role.value} in this workspace you can {ROLE_DUTIES[role]}. This needs an {needed.value} or owner.",
                        "remediation": "Ask an owner of this workspace to change your role.",
                    },
                )
            request.state.run_actor = RunActor(user["user_id"], role)
        elif path.startswith(OPS_PATH) and request.method in STATE_CHANGING_METHODS:
            roles = await asyncio.to_thread(app.state.repo_accounts.roles, user["user_id"])
            if Role.OWNER.value not in roles.values():
                return JSONResponse(status_code=403, content={"code": "forbidden_role", "message": "Only a workspace owner can change incident switches"})
        return await call_next(request)

    @app.middleware("http")
    async def workspace_id_guard(request: Request, call_next: Any) -> Any:
        workspace_id = workspace_in_path(request.scope.get("path", ""))
        if workspace_id is not None and not is_workspace_id(workspace_id):
            return JSONResponse(
                status_code=422,
                content={
                    "code": "validation_error",
                    "message": "The workspace id is not valid",
                    "request_id": request_id_var.get() or "",
                    "retryable": False,
                    "field_errors": {"path.workspace_id": "Use 1-64 letters, digits, '_', '.' or '-', starting with a letter or digit."},
                    "remediation": "Use a workspace id such as 'default'.",
                },
            )
        return await call_next(request)

    @app.middleware("http")
    async def request_context(request: Request, call_next: Any) -> Any:
        req_id = clean_request_id(request.headers.get("x-request-id")) or uuid.uuid4().hex[:12]
        token = request_id_var.set(req_id)
        started = time.monotonic()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("%s %s failed", request.method, request.url.path)
            raise
        else:
            response.headers["X-Request-ID"] = req_id
            access_logger.info(
                "%s %s %s %dms", request.method, request.url.path, response.status_code, int((time.monotonic() - started) * 1000)
            )
            return response
        finally:
            request_id_var.reset(token)

    def _request_id() -> str:
        return request_id_var.get() or uuid.uuid4().hex[:12]

    @app.exception_handler(DomainError)
    async def domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
        req_id = _request_id()
        return JSONResponse(status_code=exc.http_status, content=exc.to_envelope(req_id).to_dict())

    @app.exception_handler(SQLAlchemyError)
    async def database_error_handler(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.error("%s %s failed in the database", request.method, request.url.path, exc_info=exc)
        error = persistence_error("finish the request", exc)
        return JSONResponse(status_code=error.http_status, content=error.to_envelope(_request_id()).to_dict())

    @app.exception_handler(RequestValidationError)
    async def pydantic_validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        req_id = _request_id()
        field_errs = {
            ".".join(str(loc) for loc in err.get("loc", [])): str(err.get("msg", "Invalid field"))
            for err in exc.errors()
        }
        return JSONResponse(
            status_code=422,
            content={
                "code": "validation_error",
                "message": "Request payload failed strict schema validation",
                "request_id": req_id,
                "retryable": False,
                "field_errors": field_errs,
                "remediation": "Remove unknown fields and supply valid types.",
            },
        )

    instrument_app(app)
    ctx = ApiContext(app)
    app.state.api_context = ctx
    ctx.cards = CardService(ctx)
    ctx.card_warmer = CardWarmer(ctx.cards, pins.CARDS_AT_ONCE, ctx.dashboard_changes.notify)
    if app.state.database_dialect == "postgresql":
        conninfo = sf.kw["bind"].url.set(drivername="postgresql").render_as_string(hide_password=False)
        listener = PgChangeListener(conninfo, ctx.dashboard_changes)
        app.state.startup_hooks.append(listener.start)
        app.state.shutdown_hooks.append(listener.stop)
    run_service.register(ctx)
    for area in (auth, members, system, connectors, live, snapshots, settings, runs, dashboards, pins, cards, exports, usage):
        app.include_router(area.register(ctx))
    return app
