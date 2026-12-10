"""User-editable settings, stored as strings in the `settings` table."""

import time
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Setting
from app.security import decrypt_secret, encrypt_secret

SECRET_MASK = "********"
SECRET_KEYS = {"ai_api_key"}
_CACHE_TTL = 30.0


@dataclass
class _SettingsCache:
    value: "AppSettings | None" = None
    expires_at: float = 0.0


_cache = _SettingsCache()


def clear_cache() -> None:
    _cache.value = None
    _cache.expires_at = 0.0


class AppSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ai_provider: Literal["ollama", "openai", "anthropic", "gemini", "openrouter"] = "ollama"
    ai_model: str = "gemma3:4b"
    ai_api_key: str = ""
    ai_api_base: str = ""
    ai_temperature: float = Field(0.1, ge=0, le=2)
    ai_max_tokens: int = Field(1000, ge=16)
    ai_timeout: int = Field(30, ge=1)
    # Whether a thinking model may reason before answering, and how much. Reading a price rarely needs it, and
    # thinking uses up output tokens (and time) before the answer starts.
    ai_thinking: bool = False
    ai_reasoning_effort: Literal["low", "medium", "high"] = "low"

    confidence_threshold_price: float = Field(0.5, ge=0, le=1)
    confidence_threshold_stock: float = Field(0.5, ge=0, le=1)
    price_outlier_threshold_enabled: bool = False
    price_outlier_threshold_percent: float = Field(500, gt=0)
    price_min_floor: float = Field(0.01, ge=0)
    price_max_ceiling: float = Field(100_000, gt=0)
    max_consecutive_failures: int = Field(20, ge=1)
    skip_unchanged_pages: bool = True

    smart_scroll_enabled: bool = False
    smart_scroll_pixels: int = Field(350, ge=0)
    text_context_enabled: bool = False
    text_context_length: int = Field(5000, ge=0)
    scraper_timeout: int = Field(90_000, ge=1000)

    refresh_interval_minutes: int = Field(60, ge=1)
    forecasting_interval_hours: int = Field(24, ge=1)


def _parse(raw: dict[str, Any]) -> AppSettings:
    """Validate stored values, falling back to defaults for any that are invalid."""
    data = {k: v for k, v in raw.items() if k in AppSettings.model_fields}
    for key in SECRET_KEYS:
        if isinstance(data.get(key), str):
            data[key] = decrypt_secret(data[key])
    # Reasoning effort used to apply to OpenAI only, and always; keep thinking on for OpenAI users who chose a level.
    if "ai_thinking" not in raw and raw.get("ai_provider") == "openai":
        data["ai_thinking"] = raw.get("ai_reasoning_effort") in {"low", "medium", "high"}
    while True:
        try:
            return AppSettings.model_validate(data)
        except ValidationError as exc:
            for error in exc.errors():
                data.pop(error["loc"][0], None)


def _serialize(key: str, value: Any) -> str:
    if key in SECRET_KEYS:
        return encrypt_secret(str(value or ""))
    return str(value).lower() if isinstance(value, bool) else str(value)


async def load(db: AsyncSession, *, use_cache: bool = True) -> AppSettings:
    now = time.monotonic()
    if use_cache and _cache.value is not None and now < _cache.expires_at:
        return _cache.value
    rows = await db.execute(select(Setting.key, Setting.value))
    parsed = _parse({k: v for k, v in rows.all() if not k.startswith("_")})
    _cache.value = parsed
    _cache.expires_at = now + _CACHE_TTL
    return parsed


def merge(current: AppSettings, changes: dict[str, Any]) -> AppSettings:
    """Apply a partial update without saving it. Raises ValidationError on bad input."""
    return AppSettings.model_validate(current.model_dump() | _unmasked(changes))


async def save(db: AsyncSession, changes: dict[str, Any]) -> AppSettings:
    """Validate and persist a partial update. Raises ValidationError on bad input."""
    updated = merge(await load(db, use_cache=False), changes)
    for key in _unmasked(changes).keys() & AppSettings.model_fields.keys():
        await db.merge(Setting(key=key, value=_serialize(key, getattr(updated, key))))
    await db.commit()
    _cache.value = updated
    _cache.expires_at = time.monotonic() + _CACHE_TTL
    return updated


async def get_meta(db: AsyncSession, key: str) -> str | None:
    meta_key = key if key.startswith("_") else f"_{key}"
    return await db.scalar(select(Setting.value).where(Setting.key == meta_key))


async def set_meta(db: AsyncSession, key: str, value: str) -> None:
    meta_key = key if key.startswith("_") else f"_{key}"
    await db.merge(Setting(key=meta_key, value=value))
    await db.commit()


def _unmasked(changes: dict[str, Any]) -> dict[str, Any]:
    """Drop secrets sent back as the mask: the client never saw them, so they're unchanged."""
    return {k: v for k, v in changes.items() if not (k in SECRET_KEYS and v == SECRET_MASK)}


def public(settings: AppSettings) -> dict[str, Any]:
    data = settings.model_dump()
    for key in SECRET_KEYS:
        data[key] = SECRET_MASK if data[key] else ""
    return data
