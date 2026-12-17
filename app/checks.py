"""Price checks: claiming items, 3-tier capture/extraction, persistence, alerts, and scheduler."""

import asyncio
import hashlib
import io
import json
import logging
import random
import re
import time
from collections.abc import Coroutine, Iterable
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app import ai, analytics, database, events, extract_http, forecast, fx, metrics, notify, scraper
from app import settings as app_settings
from app.config import get_env
from app.database import utcnow
from app.logging_config import item_id_var
from app.models import Item, PriceHistory
from app.settings import AppSettings

logger = logging.getLogger(__name__)

MAX_CONCURRENT_CHECKS = 5
MIN_INTERVAL_MINUTES = 5
CLAIM_TIMEOUT = timedelta(hours=1)
CHECK_ALL_SKIPS_RECENT = timedelta(minutes=5)
MAX_JITTER_SECONDS = 30
HEARTBEAT_SECONDS = 60
AI_RECHECK = timedelta(hours=24)
STRUCTURED_VISION_RECHECK = timedelta(days=7)
MAX_HISTORY_SCREENSHOTS = 20
THUMBNAIL_WIDTH = 480
UNCERTAIN_CHANGE_PERCENT = 20
UNCERTAIN_CONFIDENCE = 0.7

PRICE_TEXT = re.compile(r"[$€£¥₹₩]\s?\d[\d.,]*|\d[\d.,]*\s?(?:[$€£¥₹₩]|\b(?:USD|EUR|GBP|CAD|AUD)\b)")
PAGE_PHRASES = (
    "add to cart",
    "add to basket",
    "add to bag",
    "buy now",
    "in stock",
    "out of stock",
    "sold out",
    "unavailable",
    "notify me",
    "pre-order",
    "limited time",
    "% off",
    "clearance",
    "sale ends",
)

_slots = asyncio.Semaphore(get_env().max_concurrent_checks)
_domain_semaphores: dict[str, asyncio.Semaphore] = {}
_tasks: set[asyncio.Task] = set()


def screenshot_file(item_id: int) -> Path:
    return get_env().screenshot_dir / f"item_{item_id}.webp"


def thumbnail_file(item_id: int) -> Path:
    return get_env().screenshot_dir / f"item_{item_id}_thumb.webp"


def legacy_screenshot_file(item_id: int) -> Path:
    return get_env().screenshot_dir / f"item_{item_id}.png"


def history_screenshot_file(filename: str) -> Path:
    return get_env().screenshot_dir / "history" / Path(filename).name


def _domain_slot(url: str) -> asyncio.Semaphore:
    host = (urlparse(url).hostname or "").lower() or "default"
    return _domain_semaphores.setdefault(host, asyncio.Semaphore(get_env().max_per_domain_checks))


def interval_minutes(item: Item, default: int) -> int:
    """Item interval, else its notification profile's, else the global default."""
    profile_interval = item.notification_profile.check_interval_minutes if item.notification_profile else None
    return max(item.check_interval_minutes or profile_interval or default, MIN_INTERVAL_MINUTES)


async def claim(
    db: AsyncSession,
    item_ids: Iterable[int] | None = None,
    *,
    active_only: bool = True,
    checked_before: datetime | None = None,
) -> list[int]:
    """Atomically mark idle (or stale) items as refreshing and return the IDs claimed."""
    now = utcnow()
    query = update(Item).where(
        or_(
            Item.is_refreshing.is_(False),
            Item.refresh_started_at.is_(None),
            Item.refresh_started_at < now - CLAIM_TIMEOUT,
        )
    )
    if active_only:
        query = query.where(Item.is_active.is_(True))
    if item_ids is not None:
        query = query.where(Item.id.in_(list(item_ids)))
    if checked_before is not None:
        query = query.where(or_(Item.last_checked.is_(None), Item.last_checked < checked_before))
    result = await db.execute(query.values(is_refreshing=True, refresh_started_at=now).returning(Item.id))
    claimed = list(result.scalars())
    await db.commit()
    return claimed


async def claim_due(db: AsyncSession, settings: AppSettings) -> list[int]:
    now = utcnow()
    items = (await db.scalars(select(Item).where(Item.is_active.is_(True)))).all()
    due = [
        item.id
        for item in items
        if item.last_checked is None
        or now - item.last_checked >= timedelta(minutes=interval_minutes(item, settings.refresh_interval_minutes))
    ]
    return await claim(db, due) if due else []


async def release_all_claims() -> None:
    """Nothing can be running at startup, so clear claims left behind by a crash or restart."""
    async with database.SessionLocal() as db:
        await db.execute(
            update(Item).where(Item.is_refreshing.is_(True)).values(is_refreshing=False, refresh_started_at=None)
        )
        await db.commit()


def spawn(coro: Coroutine) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task


def enqueue(item_ids: Iterable[int], *, jitter: bool = False, force_ai: bool = False) -> None:
    for item_id in item_ids:
        spawn(check_item(item_id, jitter=jitter, force_ai=force_ai))


async def shutdown() -> None:
    for task in list(_tasks):
        task.cancel()
    await asyncio.gather(*_tasks, return_exceptions=True)


async def check_item(item_id: int, *, jitter: bool = False, force_ai: bool = False) -> None:
    """Run a check for an already-claimed item. The claim is released however it ends."""
    token = item_id_var.set(item_id)
    started = time.monotonic()
    try:
        if jitter:
            await asyncio.sleep(random.uniform(0, MAX_JITTER_SECONDS))
        async with _slots:
            await _check(item_id, force_ai)
    except asyncio.CancelledError:
        await asyncio.shield(_release(item_id))
        raise
    except Exception as exc:
        logger.exception("Check crashed for item %d", item_id)
        try:
            async with database.SessionLocal() as db:
                settings = await app_settings.load(db)
            await _record_failure(item_id, f"Check failed: {describe(exc)}", "check_failed", settings)
            metrics.inc("checks_failed")
        except Exception:
            logger.exception("Failed to record crash for item %d", item_id)
            await _release(item_id)
    finally:
        metrics.observe_duration(time.monotonic() - started)
        events.bus.publish("item.updated", {"id": item_id})
        item_id_var.reset(token)


def _should_try_http_fast_path(item: Item, force_ai: bool) -> bool:
    if force_ai or item.extraction_mode not in {"auto", "http"}:
        return False
    if item.extraction_mode == "http":
        return True
    return (
        item.ai_checked_at is not None
        and item.screenshot_updated_at is not None
        and utcnow() - item.ai_checked_at < STRUCTURED_VISION_RECHECK
    )


def _should_use_dom_structured(item: Item, capture: scraper.Capture, force_ai: bool) -> bool:
    if force_ai or item.extraction_mode != "auto" or capture.structured is None:
        return False
    if capture.structured.price is None and capture.structured.in_stock is not False:
        return False
    return item.ai_checked_at is not None and utcnow() - item.ai_checked_at < STRUCTURED_VISION_RECHECK


async def _try_tier0_http(item: Item, settings: AppSettings) -> bool:
    """Attempt fast HTTP extraction. Return True when the check is fully handled."""
    events.bus.publish("item.checking", {"id": item.id, "stage": "fetching"})
    http_res = await extract_http.fetch_structured(
        item.url,
        selector=item.selector,
        etag=item.http_etag,
        last_modified=item.http_last_modified,
        timeout_ms=settings.scraper_timeout,
    )
    if http_res is not None and http_res.not_modified:
        await _record_skip(item.id, method="http_304", etag=http_res.etag, last_modified=http_res.last_modified)
        metrics.inc("http_fast_path")
        metrics.inc("checks_skipped")
        return True
    if http_res is not None and http_res.extraction is not None:
        fp = page_fingerprint_text(http_res.selector_text or http_res.text, http_res.text)
        await _commit_extraction(
            item_id=item.id,
            extraction=http_res.extraction,
            settings=settings,
            method=http_res.method or "json_ld",
            fingerprint=fp,
            title=http_res.title,
            usage=ai.AIUsage(),
            raw_screenshot=None,
            used_ai=False,
            etag=http_res.etag,
            last_modified=http_res.last_modified,
        )
        metrics.inc("http_fast_path")
        metrics.inc("checks_ok")
        return True
    if item.extraction_mode == "http":
        await _record_failure(item.id, "No structured price found via HTTP", "scrape_failed", settings)
        metrics.inc("checks_failed")
        return True
    return False


async def _capture_with_browser(item: Item, settings: AppSettings) -> scraper.Capture | None:
    events.bus.publish("item.checking", {"id": item.id, "stage": "rendering"})
    try:
        return await scraper.capture(
            item.url,
            selector=item.selector,
            scroll_pixels=settings.smart_scroll_pixels if settings.smart_scroll_enabled else 0,
            timeout_ms=settings.scraper_timeout,
        )
    except Exception as exc:
        if isinstance(exc, scraper.ScrapeError) and exc.capture:
            await _save_screenshot(item.id, exc.capture.screenshot)
        await _record_failure(item.id, describe(exc), "scrape_failed", settings)
        metrics.inc("checks_failed")
        return None


async def _check(item_id: int, force_ai: bool = False) -> None:
    async with database.SessionLocal() as db:
        item = await db.get(Item, item_id)
        settings = await app_settings.load(db)
    if item is None:
        return
    logger.info("Checking item %d: %s", item_id, item.name)

    async with _domain_slot(item.url):
        if _should_try_http_fast_path(item, force_ai) and await _try_tier0_http(item, settings):
            return
        capture = await _capture_with_browser(item, settings)
        if capture is None:
            return

    screenshot_ts, full_webp = await _save_screenshot(item_id, capture.screenshot)
    fingerprint = page_fingerprint(capture)

    if not force_ai and item.extraction_mode != "vision" and can_skip_ai(item, capture, fingerprint, settings):
        await _record_skip(item_id, screenshot_ts=screenshot_ts)
        metrics.inc("ai_skips")
        metrics.inc("checks_skipped")
        return

    if _should_use_dom_structured(item, capture, force_ai):
        assert capture.structured is not None
        await _commit_extraction(
            item_id=item_id,
            extraction=capture.structured,
            settings=settings,
            method=f"dom_{capture.structured_method or 'structured'}",
            fingerprint=fingerprint,
            title=capture.title,
            usage=ai.AIUsage(),
            raw_screenshot=full_webp,
            screenshot_ts=screenshot_ts,
            used_ai=False,
        )
        metrics.inc("checks_ok")
        return

    events.bus.publish("item.checking", {"id": item_id, "stage": "extracting"})
    try:
        extraction, usage = await ai.extract_detailed(
            capture.screenshot,
            settings,
            url=item.url,
            page_text=capture.text[: settings.text_context_length] if settings.text_context_enabled else None,
            custom_prompt=item.custom_prompt,
            last_price=item.current_price,
            item_name=item.name or scraper.product_name(capture.title),
            crop_box=ai.parse_crop_box(item.crop_box),
        )
    except Exception as exc:
        await _record_failure(item_id, f"AI extraction failed: {describe(exc)}", "ai_failed", settings, ai_call=True)
        metrics.inc("ai_calls")
        metrics.inc("checks_failed")
        return

    metrics.inc("ai_calls")
    metrics.inc("checks_ok")
    await _commit_extraction(
        item_id=item_id,
        extraction=extraction,
        settings=settings,
        method="vision",
        fingerprint=fingerprint,
        title=capture.title,
        usage=usage,
        raw_screenshot=full_webp,
        screenshot_ts=screenshot_ts,
        used_ai=True,
    )


async def _send_commit_alerts(
    db: AsyncSession,
    item: Item,
    *,
    old_price: float | None,
    old_stock: bool | None,
    previous_low: float | None,
    median_90d: float | None,
    old_product_best: float | None,
) -> None:
    if item.notification_profile is None:
        return
    public_url = get_env().public_url
    alerts_to_send = notify.build_alerts(
        item, old_price, old_stock, previous_low, median_90d=median_90d, public_url=public_url
    )
    if item.product is not None and (
        prod_alert := notify.product_best_price_alert(item.product, item, old_product_best, public_url=public_url)
    ):
        alerts_to_send.append(prod_alert)
    if alerts_to_send:
        shot_path = screenshot_file(item.id)
        await notify.deliver_alerts(
            db, item, alerts_to_send, screenshot_path=str(shot_path) if shot_path.is_file() else None
        )


def _update_item_meta(
    item: Item,
    *,
    method: str,
    fingerprint: str,
    title: str,
    usage: ai.AIUsage,
    used_ai: bool,
    screenshot_ts: datetime | None,
    etag: str | None,
    last_modified: str | None,
) -> None:
    if not item.name and title:
        item.name = scraper.product_name(title)
    item.page_fingerprint = fingerprint
    item.last_extraction_method = method
    if etag is not None:
        item.http_etag = etag
    if last_modified is not None:
        item.http_last_modified = last_modified
    if screenshot_ts is not None:
        item.screenshot_updated_at = screenshot_ts
    if used_ai:
        item.ai_checked_at = utcnow()
        item.ai_calls += 1
        item.ai_input_tokens += usage.prompt_tokens
        item.ai_output_tokens += usage.completion_tokens
        item.ai_cost_usd = round((item.ai_cost_usd or 0.0) + usage.cost_usd, 6)
    item.is_refreshing, item.refresh_started_at = False, None


async def _commit_extraction(
    *,
    item_id: int,
    extraction: ai.Extraction,
    settings: AppSettings,
    method: str,
    fingerprint: str,
    title: str,
    usage: ai.AIUsage,
    raw_screenshot: bytes | None,
    used_ai: bool,
    screenshot_ts: datetime | None = None,
    etag: str | None = None,
    last_modified: str | None = None,
) -> None:
    async with database.SessionLocal() as db:
        item = await db.get(Item, item_id)
        if item is None:
            _unlink_item_files(item_id)
            return

        profile = item.notification_profile
        old_product_best = None
        if profile is not None and item.product_id is not None:
            old_product_best = await db.scalar(
                select(func.min(Item.current_price)).where(
                    Item.product_id == item.product_id, Item.current_price.is_not(None)
                )
            )
        old_price, old_stock = item.current_price, item.in_stock

        previous_low = None
        if profile is not None and profile.notify_on_new_low:
            if item.first_recorded_at is not None and item.min_price_all is not None:
                if utcnow() - item.first_recorded_at >= analytics.LOW_MIN_HISTORY:
                    previous_low = float(item.min_price_all)
            else:
                previous_low = await analytics.previous_low(db, item_id, settings.confidence_threshold_price)

        median_90d = (
            await analytics.median_recent_price(db, item_id, settings.confidence_threshold_price)
            if profile is not None and profile.notify_below_median_percent
            else None
        )

        if history := apply_extraction(item, extraction, settings):
            history.extraction_method = method
            if used_ai:
                history.input_tokens, history.output_tokens, history.cost_usd = (
                    usage.prompt_tokens,
                    usage.completion_tokens,
                    usage.cost_usd,
                )
            else:
                history.ai_model = history.ai_provider = None
            price_changed = old_price is None or (
                item.current_price is not None and abs(float(item.current_price) - float(old_price)) >= 0.005
            )
            if raw_screenshot and price_changed:
                history.screenshot_file = await _save_history_screenshot(item_id, raw_screenshot, history.timestamp)
            db.add(history)

        _update_item_meta(
            item,
            method=method,
            fingerprint=fingerprint,
            title=title,
            usage=usage,
            used_ai=used_ai,
            screenshot_ts=screenshot_ts,
            etag=etag,
            last_modified=last_modified,
        )
        await db.flush()
        await analytics.refresh_item_summary(db, item_id, settings.confidence_threshold_price)
        await db.commit()
        await _send_commit_alerts(
            db,
            item,
            old_price=old_price,
            old_stock=old_stock,
            previous_low=previous_low,
            median_90d=median_90d,
            old_product_best=old_product_best,
        )


def page_fingerprint_text(scoped_text: str, full_text: str) -> str:
    prices = sorted({re.sub(r"\s", "", match) for match in PRICE_TEXT.findall(scoped_text)})
    lowered = full_text.lower()
    phrases = [phrase for phrase in PAGE_PHRASES if phrase in lowered]
    return hashlib.sha256(json.dumps([prices, phrases]).encode()).hexdigest()


def page_fingerprint(capture: scraper.Capture) -> str:
    """Hash of the prices and stock/sale wording on the page: what a check cares about, ignoring the rest."""
    return page_fingerprint_text(capture.selector_text or capture.text, capture.text)


def can_skip_ai(item: Item, capture: scraper.Capture, fingerprint: str, settings: AppSettings) -> bool:
    """True only when the page provably still shows what the last AI check found."""
    if not settings.skip_unchanged_pages or item.page_fingerprint != fingerprint:
        return False
    if item.ai_checked_at is None or utcnow() - item.ai_checked_at >= AI_RECHECK:
        return False
    if item.last_error or item.current_price is None:
        return False
    shown = (ai.parse_price(match) for match in PRICE_TEXT.findall(capture.selector_text or capture.text))
    return any(price is not None and abs(price - float(item.current_price)) < 0.005 for price in shown)


def apply_extraction(item: Item, extraction: ai.Extraction, settings: AppSettings) -> PriceHistory | None:
    """Update an item from a successful extraction and return the history row to store, if any."""
    price, price_confidence = extraction.price, extraction.price_confidence
    now = utcnow()
    item.last_checked = now
    item.consecutive_failures = 0
    item.last_error = item.error_type = None

    if price is not None and (problem := _price_problem(price, item.current_price, settings)):
        item.last_error, item.error_type = problem
        return None

    if extraction.in_stock is not None and extraction.in_stock_confidence >= settings.confidence_threshold_stock:
        item.in_stock, item.in_stock_confidence = extraction.in_stock, extraction.in_stock_confidence

    if price is None:
        if extraction.in_stock is not False:
            item.last_error, item.error_type = "No price found on the page", "no_price"
        return None

    if not item.currency:
        item.currency = extraction.currency or ai.infer_currency(item.url)

    if price_confidence < settings.confidence_threshold_price:
        item.last_error = f"Found {price:.2f} with only {price_confidence:.0%} confidence, so it wasn't applied"
        item.error_type = "low_confidence"
    else:
        old_price = item.current_price
        if (
            old_price
            and abs(price - old_price) / old_price * 100 > UNCERTAIN_CHANGE_PERCENT
            and price_confidence < UNCERTAIN_CONFIDENCE
        ):
            item.last_error = f"Large price change with only {price_confidence:.0%} confidence; please verify"
            item.error_type = "low_confidence"
        item.current_price, item.current_price_confidence = price, price_confidence
        item.price_high = extraction.price_high
        item.regular_price = extraction.regular_price
        item.promotion = extraction.promotion

    return PriceHistory(
        item_id=item.id,
        timestamp=now,
        price=price,
        price_confidence=price_confidence,
        price_high=extraction.price_high,
        regular_price=extraction.regular_price,
        promotion=extraction.promotion,
        in_stock=extraction.in_stock,
        in_stock_confidence=extraction.in_stock_confidence,
        ai_model=settings.ai_model,
        ai_provider=settings.ai_provider,
    )


def _price_problem(price: float, old_price: float | None, settings: AppSettings) -> tuple[str, str] | None:
    low, high = settings.price_min_floor, settings.price_max_ceiling
    if not low <= price <= high:
        return f"Rejected {price:.2f}: outside the allowed range {low:g} to {high:g}", "price_out_of_bounds"
    if settings.price_outlier_threshold_enabled and old_price:
        change = (price - old_price) / old_price * 100
        limit = settings.price_outlier_threshold_percent
        if abs(change) > limit:
            return (
                f"Rejected {price:.2f}: a {change:+.0f}% change exceeds the {limit:g}% outlier limit",
                "outlier_rejected",
            )
    return None


async def _record_skip(
    item_id: int,
    *,
    method: str | None = None,
    screenshot_ts: datetime | None = None,
    etag: str | None = None,
    last_modified: str | None = None,
) -> None:
    logger.info("Item %d: page unchanged, skipped the AI", item_id)
    values: dict = {
        "last_checked": utcnow(),
        "consecutive_failures": 0,
        "ai_skips": Item.ai_skips + 1,
        "is_refreshing": False,
        "refresh_started_at": None,
    }
    if method is not None:
        values["last_extraction_method"] = method
    if screenshot_ts is not None:
        values["screenshot_updated_at"] = screenshot_ts
    if etag is not None:
        values["http_etag"] = etag
    if last_modified is not None:
        values["http_last_modified"] = last_modified
    async with database.SessionLocal() as db:
        await db.execute(update(Item).where(Item.id == item_id).values(**values))
        await db.commit()


async def _record_failure(
    item_id: int, message: str, error_type: str, settings: AppSettings, *, ai_call: bool = False
) -> None:
    logger.warning("Check failed for item %d: %s", item_id, message)
    paused_reason: str | None = None
    async with database.SessionLocal() as db:
        item = await db.get(Item, item_id)
        if item is None:
            return
        item.last_checked = utcnow()
        item.consecutive_failures += 1
        item.ai_calls += int(ai_call)
        item.last_error, item.error_type = message, error_type
        if item.consecutive_failures >= settings.max_consecutive_failures:
            item.is_active = False
            paused_reason = f"Paused after {item.consecutive_failures} failed checks in a row. Last error: {message}"
            item.last_error, item.error_type = paused_reason, "auto_deactivated"
        item.is_refreshing, item.refresh_started_at = False, None
        await db.commit()

        if paused_reason and item.notification_profile and item.notification_profile.notify_on_error:
            alert = notify.auto_paused_alert(item, paused_reason, public_url=get_env().public_url)
            await notify.deliver_alerts(db, item, [alert])


async def _release(item_id: int) -> None:
    async with database.SessionLocal() as db:
        await db.execute(update(Item).where(Item.id == item_id).values(is_refreshing=False, refresh_started_at=None))
        await db.commit()


def _to_webp_and_thumb(raw_bytes: bytes) -> tuple[bytes, bytes]:
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            already_webp = img.format == "WEBP"
            rgb = img.convert("RGB")
            if already_webp:
                full_webp = raw_bytes
            else:
                full_buf = io.BytesIO()
                rgb.save(full_buf, format="WEBP", quality=85, method=2)
                full_webp = full_buf.getvalue()

            if rgb.width > THUMBNAIL_WIDTH:
                ratio = THUMBNAIL_WIDTH / rgb.width
                thumb = rgb.resize((THUMBNAIL_WIDTH, max(1, int(rgb.height * ratio))), Image.Resampling.BILINEAR)
            else:
                thumb = rgb
            thumb_buf = io.BytesIO()
            thumb.save(thumb_buf, format="WEBP", quality=78, method=2)
            return full_webp, thumb_buf.getvalue()
    except Exception:
        return raw_bytes, raw_bytes


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


async def _save_screenshot(item_id: int, raw_bytes: bytes) -> tuple[datetime, bytes]:
    def write() -> bytes:
        full_webp, thumb_webp = _to_webp_and_thumb(raw_bytes)
        _write_atomic(screenshot_file(item_id), full_webp)
        _write_atomic(thumbnail_file(item_id), thumb_webp)
        return full_webp

    full_webp = await asyncio.to_thread(write)
    return utcnow(), full_webp


async def _save_history_screenshot(item_id: int, webp_or_raw: bytes, ts: datetime) -> str:
    filename = f"item_{item_id}_{int(ts.timestamp())}.webp"

    def write() -> None:
        data = webp_or_raw if webp_or_raw[:4] == b"RIFF" else _to_webp_and_thumb(webp_or_raw)[0]
        target = history_screenshot_file(filename)
        _write_atomic(target, data)

        siblings = sorted(
            target.parent.glob(f"item_{item_id}_*.webp"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in siblings[MAX_HISTORY_SCREENSHOTS:]:
            old.unlink(missing_ok=True)

    await asyncio.to_thread(write)
    return filename


def _unlink_item_files(item_id: int) -> None:
    screenshot_file(item_id).unlink(missing_ok=True)
    thumbnail_file(item_id).unlink(missing_ok=True)
    legacy_screenshot_file(item_id).unlink(missing_ok=True)
    hist_dir = get_env().screenshot_dir / "history"
    if hist_dir.is_dir():
        for old in hist_dir.glob(f"item_{item_id}_*.webp"):
            old.unlink(missing_ok=True)


def describe(exc: Exception) -> str:
    """First line of an exception's message, short enough to show in the UI."""
    message = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    return message[:300]


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


async def run_scheduler() -> None:
    """Every minute, start checks for items that are due, and refresh forecasts/FX on their schedule."""
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        try:
            async with database.SessionLocal() as db:
                settings = await app_settings.load(db)
                due = await claim_due(db, settings)
                last_forecast = _parse_iso(await app_settings.get_meta(db, "_last_forecast_at"))
                last_fx = _parse_iso(await app_settings.get_meta(db, "_last_fx_at"))

            if due:
                logger.info("%d items due for a check", len(due))
                enqueue(due, jitter=True)

            now = utcnow()
            if last_forecast is None or now - last_forecast >= timedelta(hours=settings.forecasting_interval_hours):
                spawn(forecast.forecast_all())
            if last_fx is None or now - last_fx >= fx.STALE_AFTER:

                async def _refresh_fx() -> None:
                    async with database.SessionLocal() as fx_db:
                        await fx.refresh_rates(fx_db)
                        await app_settings.set_meta(fx_db, "_last_fx_at", utcnow().isoformat())

                spawn(_refresh_fx())
        except Exception:
            logger.exception("Scheduler tick failed")
