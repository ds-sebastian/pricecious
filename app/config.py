"""Centralized environment configuration."""

import logging
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AliasChoices, BeforeValidator, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


def _parse_optional_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        logger.warning("Ignoring non-integer viewport dimension: %r", value)
        return None


OptionalInt = Annotated[int | None, BeforeValidator(_parse_optional_int)]


def normalize_database_url(url: str) -> str:
    url = url.strip()
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url.removeprefix("postgresql://")
    if url.startswith("postgres://"):
        return "postgresql+asyncpg://" + url.removeprefix("postgres://")
    if url.startswith("sqlite:///") and not url.startswith("sqlite+aiosqlite:///"):
        return "sqlite+aiosqlite:///" + url.removeprefix("sqlite:///")
    return url


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///data/pricecious.db"
    browserless_url: str = "ws://browserless:3000"
    browserless_token: str = ""
    browserless_block_ads: bool = False
    browserless_stealth: bool = False
    browserless_headless: str = ""
    browserless_viewport_width: OptionalInt = None
    browserless_viewport_height: OptionalInt = None

    screenshot_dir: Path = Path("screenshots")
    static_dir: Path = Path("static")
    cors_origins: str = ""
    log_level: str = "INFO"
    log_format: Literal["text", "json"] = "text"
    sql_echo: bool = False

    public_url: str = Field(
        default="",
        validation_alias=AliasChoices("PRICECIOUS_PUBLIC_URL", "PUBLIC_URL"),
    )
    secret_key: str = Field(
        default="",
        validation_alias=AliasChoices("PRICECIOUS_SECRET_KEY", "SECRET_KEY"),
    )
    auth_password: str = Field(
        default="",
        validation_alias=AliasChoices("PRICECIOUS_AUTH_PASSWORD", "AUTH_PASSWORD"),
    )
    auth_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("PRICECIOUS_API_KEY", "AUTH_API_KEY"),
    )
    auth_trusted_header: str = Field(
        default="",
        validation_alias=AliasChoices("PRICECIOUS_TRUSTED_AUTH_HEADER", "AUTH_TRUSTED_HEADER"),
    )

    max_concurrent_checks: int = Field(default=5, ge=1, le=50)
    max_per_domain_checks: int = Field(default=2, ge=1, le=20)

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_db_url(cls, value: Any) -> str:
        if not value or not isinstance(value, str):
            return "sqlite+aiosqlite:///data/pricecious.db"
        return normalize_database_url(value)

    @field_validator("public_url", mode="after")
    @classmethod
    def _strip_public_url(cls, value: str) -> str:
        return value.strip().rstrip("/")

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: Any) -> str:
        return str(value or "INFO").strip().upper()

    @field_validator("log_format", mode="before")
    @classmethod
    def _lower_log_format(cls, value: Any) -> str:
        val = str(value or "text").strip().lower()
        return val if val in {"text", "json"} else "text"

    def trusted_origins(self) -> set[str]:
        origins = {o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()}
        if "*" in origins:
            logger.warning("Ignoring wildcard in CORS_ORIGINS; list trusted origins explicitly")
            origins.discard("*")
        return origins


@lru_cache(maxsize=1)
def get_env() -> EnvSettings:
    return EnvSettings()


def reset_env() -> None:
    get_env.cache_clear()
