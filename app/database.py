"""Async database engine lifecycle, custom column types, and UTC time helpers."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import DateTime, Numeric, TypeDecorator, event
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import get_env


class _DBState:
    engine: AsyncEngine | None = None
    url: str | None = None
    sessionmaker: async_sessionmaker[AsyncSession] | None = None


_db = _DBState()


def database_url() -> str:
    return get_env().database_url


def _ensure_sqlite_dir(url: str) -> None:
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite" and parsed.database and parsed.database != ":memory:":
        Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)


def _configure_sqlite(sync_engine: Any) -> None:
    @event.listens_for(sync_engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA cache_size=-32000")
        cursor.execute("PRAGMA temp_store=MEMORY")
        cursor.close()


def get_engine() -> AsyncEngine:
    env = get_env()
    if _db.engine is None or _db.url != env.database_url:
        _ensure_sqlite_dir(env.database_url)
        is_sqlite = make_url(env.database_url).get_backend_name() == "sqlite"
        eng = create_async_engine(env.database_url, pool_pre_ping=not is_sqlite, echo=env.sql_echo)
        if is_sqlite:
            _configure_sqlite(eng.sync_engine)
        _db.engine = eng
        _db.url = env.database_url
        _db.sessionmaker = async_sessionmaker(eng, expire_on_commit=False)
    return _db.engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    if _db.sessionmaker is None or _db.url != get_env().database_url:
        get_engine()
    assert _db.sessionmaker is not None
    return _db.sessionmaker


def SessionLocal() -> AsyncSession:
    return get_sessionmaker()()


async def dispose() -> None:
    from app import settings as app_settings

    app_settings.clear_cache()
    if _db.engine is not None:
        await _db.engine.dispose()
        _db.engine = None
        _db.url = None
        _db.sessionmaker = None


class Base(DeclarativeBase):
    pass


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC timestamp stored consistently in both PostgreSQL and SQLite."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


MoneyType = Numeric(12, 2, asdecimal=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with SessionLocal() as session:
        yield session


def utcnow() -> datetime:
    """Timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def __getattr__(name: str) -> Any:
    if name == "engine":
        return get_engine()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
