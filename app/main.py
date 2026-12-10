import logging
import uuid
from contextlib import asynccontextmanager
from typing import Annotated
from urllib.parse import parse_qsl, urlencode

from fastapi import Depends, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException

from app import ai, checks, database, extract_http, metrics, rss, scraper, security
from app.api import router
from app.config import get_env
from app.logging_config import configure_logging, request_id_var

env = get_env()
configure_logging(env.log_level, env.log_format)
logger = logging.getLogger(__name__)
DB = Annotated[AsyncSession, Depends(database.get_db)]


@asynccontextmanager
async def lifespan(_: FastAPI):
    await ai.start()
    await extract_http.start()
    await checks.release_all_claims()
    try:
        await scraper.start()
    except scraper.ScrapeError as exc:
        logger.warning("%s. Will retry on the first check.", exc)
    checks.spawn(checks.run_scheduler())
    yield
    await checks.shutdown()
    await scraper.stop()
    await extract_http.stop()
    await ai.stop()
    await database.dispose()


app = FastAPI(title="Pricecious", lifespan=lifespan)

TRUSTED_ORIGINS = env.trusted_origins()
if TRUSTED_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(TRUSTED_ORIGINS),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


def _own_origin(request: Request) -> str:
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc))
    return f"{scheme}://{host.split(',')[0].strip()}"


@app.middleware("http")
async def reject_cross_origin_writes(request: Request, call_next):
    """There is no mandatory login, so stop other websites from making a visitor's browser change anything."""
    if request.url.path.startswith("/api/") and request.method not in {"GET", "HEAD", "OPTIONS"}:
        trusted = get_env().trusted_origins()
        origin = request.headers.get("origin", "").rstrip("/")
        if origin:
            allowed = origin in trusted or origin == _own_origin(request)
        else:
            allowed = request.headers.get("sec-fetch-site") != "cross-site"
        if not allowed:
            return JSONResponse({"detail": "Cross-origin requests are not allowed"}, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def enforce_optional_auth(request: Request, call_next):
    if security.auth_enabled() and request.method != "OPTIONS":
        path = request.url.path
        protected = (path.startswith("/api/") and not path.startswith("/api/auth/")) or path.startswith("/screenshots/")
        if protected and security.authenticated_user(request) is None:
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
    return await call_next(request)


@app.middleware("http")
async def attach_request_id(request: Request, call_next):
    token = request_id_var.set(uuid.uuid4().hex[:8])
    try:
        return await call_next(request)
    finally:
        request_id_var.reset(token)


class SelectiveGZipMiddleware:
    def __init__(self, app):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=500)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] == "/api/events":
            await self.app(scope, receive, send)
            return
        await self.gzip(scope, receive, send)


app.add_middleware(SelectiveGZipMiddleware)


class MethodOverride:
    """Let the web UI send PUT and DELETE as POST ?_method=...: some reverse-proxy firewalls only let GET and POST
    through (the OWASP Core Rule Set does by default). The REST routes themselves are unchanged."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "POST" and scope["path"].startswith("/api/"):
            query = parse_qsl(scope["query_string"].decode("latin-1"), keep_blank_values=True)
            method = next((value.upper() for key, value in query if key == "_method"), None)
            if method in {"PUT", "DELETE"}:
                rest = urlencode([(key, value) for key, value in query if key != "_method"])
                scope = dict(scope, method=method, query_string=rest.encode("latin-1"))
        await self.app(scope, receive, send)


app.add_middleware(MethodOverride)  # outermost, so everything after it sees the real method


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/metrics", include_in_schema=False)
async def prometheus_metrics(db: DB) -> PlainTextResponse:
    body = await metrics.render_prometheus(db)
    return PlainTextResponse(body, media_type="text/plain; version=0.0.4; charset=utf-8")


@app.get("/feed.xml", include_in_schema=False)
async def atom_feed(db: DB) -> Response:
    body = await rss.render_atom_feed(db, public_url=get_env().public_url)
    return Response(content=body, media_type="application/atom+xml; charset=utf-8")


app.include_router(router)


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "DELETE"], include_in_schema=False)
def api_not_found(path: str):
    raise HTTPException(404, "Not found")


class CachedStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        query = scope.get("query_string", b"")
        if b"v=" in query:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "public, max-age=60"
        return response


env.screenshot_dir.mkdir(parents=True, exist_ok=True)
app.mount("/screenshots", CachedStaticFiles(directory=env.screenshot_dir), name="screenshots")


class SPAStaticFiles(StaticFiles):
    """Serve the built frontend, falling back to index.html for client-side routes."""

    async def get_response(self, path: str, scope):
        try:
            response = await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            response = await super().get_response("index.html", scope)
            response.headers["Cache-Control"] = "no-cache"
            return response

        if path.startswith("assets/"):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif path in {"", "index.html"}:
            response.headers["Cache-Control"] = "no-cache"
        return response


if env.static_dir.is_dir():
    app.mount("/", SPAStaticFiles(directory=env.static_dir, html=True), name="frontend")
