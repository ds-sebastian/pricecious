"""Migrations must produce the schema the models describe (tested on SQLite, plus Postgres when configured)."""

import os
import subprocess
import sys

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.database import Base

POSTGRES_URL = os.getenv("TEST_POSTGRES_URL", "")


def alembic_cycle(db_url: str) -> None:
    script = (
        "from alembic import command; "
        "from alembic.config import Config; "
        "c = Config('alembic.ini'); "
        "command.upgrade(c, 'head'); "
        "command.downgrade(c, '-1'); "
        "command.upgrade(c, 'head')"
    )
    subprocess.run(
        [sys.executable, "-c", script],
        env=os.environ | {"DATABASE_URL": db_url},
        check=True,
    )


async def test_sqlite_migrations_match_models(tmp_path):
    db_url = f"sqlite+aiosqlite:///{tmp_path / 'migrations.db'}"
    alembic_cycle(db_url)

    engine = create_async_engine(db_url)
    async with engine.connect() as conn:
        diff = await conn.run_sync(lambda sync: compare_metadata(MigrationContext.configure(sync), Base.metadata))
    await engine.dispose()
    assert diff == []


@pytest.mark.skipif(not POSTGRES_URL, reason="set TEST_POSTGRES_URL to run Postgres migration tests")
async def test_migrations_match_models():
    engine = create_async_engine(POSTGRES_URL.replace("postgresql://", "postgresql+asyncpg://", 1))
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))

    alembic_cycle(POSTGRES_URL)

    async with engine.connect() as conn:
        diff = await conn.run_sync(lambda sync: compare_metadata(MigrationContext.configure(sync), Base.metadata))
    await engine.dispose()
    assert diff == []
