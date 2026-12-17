import asyncio
import csv
import io
import json
import time
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, cast
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy import case, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app import ai, analytics, checks, events, forecast, fx, notify, scraper, security
from app import settings as app_settings
from app.database import Base, get_db, utcnow
from app.models import Item, ItemTag, NotificationLog, NotificationProfile, PriceHistory, Product, Tag
from app.schemas import (
    AIModelStats,
    AIStatsOut,
    AITest,
    AITestResult,
    Analytics,
    AuthStatusOut,
    BulkResult,
    ExtractionMode,
    FXRatesOut,
    HistoryBulk,
    HistoryFilters,
    HistoryOut,
    HistoryPage,
    HistoryQuery,
    HistoryUpdate,
    ImportItemIn,
    ImportPayload,
    ImportResult,
    ItemBulk,
    ItemIn,
    ItemOut,
    LoginIn,
    NotificationLogOut,
    NotificationTest,
    ProductIn,
    ProductOut,
    ProfileIn,
    ProfileOut,
    TagOut,
)
from app.urls import UnsafeURLError, validate_url_async

router = APIRouter(prefix="/api")
DB = Annotated[AsyncSession, Depends(get_db)]

_ITEM_COLUMNS = [column.key for column in Item.__table__.columns]
_VALID_MODES: dict[str, ExtractionMode] = {"auto": "auto", "http": "http", "browser": "browser", "vision": "vision"}


async def _get[T: Base](db: AsyncSession, model: type[T], object_id: int) -> T:
    obj = await db.get(model, object_id, populate_existing=True)
    if obj is None:
        raise HTTPException(404, f"{model.__name__} {object_id} not found")
    return obj


def _apply_fields(obj: Any, data: dict[str, Any]) -> None:
    for key, value in data.items():
        setattr(obj, key, value)


async def sync_item_tags(db: AsyncSession, item: Item, raw_tags: str | None) -> None:
    names = list(dict.fromkeys(t.strip() for t in (raw_tags or "").split(",") if t.strip()))
    item.tags = ", ".join(names) or None
    await db.execute(delete(ItemTag).where(ItemTag.item_id == item.id))
    if not names:
        return
    existing_tags = {tag.name: tag.id for tag in (await db.scalars(select(Tag).where(Tag.name.in_(names)))).all()}
    for name in names:
        tag_id = existing_tags.get(name)
        if tag_id is None:
            tag = Tag(name=name)
            db.add(tag)
            await db.flush()
            tag_id = existing_tags[name] = tag.id
        db.add(ItemTag(item_id=item.id, tag_id=tag_id))


async def _items_out(db: AsyncSession, items: list[Item]) -> list[ItemOut]:
    if not items:
        return []
    settings = await app_settings.load(db)
    deals = await analytics.deals(db, items, settings.confidence_threshold_price)
    sparks = await analytics.sparklines(db, [item.id for item in items], settings.confidence_threshold_price)
    return [
        _item_out(item, settings.refresh_interval_minutes, deals.get(item.id), sparks.get(item.id, []))
        for item in items
    ]


def _item_out(item: Item, default_interval: int, deal: str | None, sparkline: list[float] | None = None) -> ItemOut:
    interval = checks.interval_minutes(item, default_interval)
    version = int(item.screenshot_updated_at.timestamp()) if item.screenshot_updated_at else None
    columns: dict[str, Any] = {key: getattr(item, key) for key in _ITEM_COLUMNS}
    columns["currency"] = item.currency or ai.infer_currency(item.url)
    columns["extraction_mode"] = cast(ExtractionMode, item.extraction_mode or "auto")
    return ItemOut(
        **columns,
        interval=interval,
        next_check=item.last_checked + timedelta(minutes=interval) if item.last_checked else None,
        screenshot_url=f"/screenshots/{checks.screenshot_file(item.id).name}?v={version}"
        if version is not None
        else None,
        thumbnail_url=f"/screenshots/{checks.thumbnail_file(item.id).name}?v={version}"
        if version is not None
        else None,
        deal=cast(Literal["lowest_seen", "lowest_90d"] | None, deal),
        sparkline=sparkline or [],
    )


async def _validate_item(db: AsyncSession, data: ItemIn, current_url: str | None = None) -> None:
    if data.url != current_url:
        try:
            await validate_url_async(data.url)
        except UnsafeURLError as exc:
            raise HTTPException(422, str(exc)) from None
    if data.notification_profile_id is not None:
        await _get(db, NotificationProfile, data.notification_profile_id)
    if data.product_id is not None:
        await _get(db, Product, data.product_id)


# Auth & SSE


@router.get("/auth/status")
async def auth_status(request: Request) -> AuthStatusOut:
    enabled = security.auth_enabled()
    user = security.authenticated_user(request)
    return AuthStatusOut(
        enabled=enabled,
        authenticated=user is not None,
        password_login=security.password_login_enabled(),
        user=user if enabled else None,
    )


@router.post("/auth/login")
async def login(data: LoginIn, response: Response) -> AuthStatusOut:
    if not security.password_login_enabled():
        raise HTTPException(400, "Password login is not enabled")
    if not security.verify_password(data.password):
        raise HTTPException(401, "Invalid password")
    token = security.create_session_token("admin")
    response.set_cookie(
        key=security.SESSION_COOKIE_NAME,
        value=token,
        max_age=security.SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
    )
    return AuthStatusOut(enabled=True, authenticated=True, password_login=True, user="admin")


@router.post("/auth/logout", status_code=204)
async def logout(response: Response) -> None:
    response.delete_cookie(key=security.SESSION_COOKIE_NAME)


@router.get("/events")
async def stream_events(request: Request) -> StreamingResponse:
    async def event_generator():
        yield "event: connected\ndata: {}\n\n"
        async with events.bus.subscription() as queue:
            while not await request.is_disconnected():
                try:
                    event_name, payload = await asyncio.wait_for(queue.get(), timeout=25.0)
                    yield f"event: {event_name}\ndata: {json.dumps(payload)}\n\n"
                except TimeoutError:
                    yield ": keepalive\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# Items


@router.get("/items")
async def list_items(db: DB) -> list[ItemOut]:
    return await _items_out(db, list(await db.scalars(select(Item).order_by(Item.id))))


@router.post("/items", status_code=201)
async def create_item(data: ItemIn, db: DB) -> ItemOut:
    await _validate_item(db, data)
    payload = data.model_dump()
    if payload["notification_profile_id"] is None:
        if default_pid := await db.scalar(
            select(NotificationProfile.id).where(NotificationProfile.is_default.is_(True)).limit(1)
        ):
            payload["notification_profile_id"] = default_pid
    item = Item(**payload)
    db.add(item)
    await db.flush()
    await sync_item_tags(db, item, data.tags)
    await db.commit()
    item = await _get(db, Item, item.id)
    events.bus.publish("item.created", {"id": item.id})
    return (await _items_out(db, [item]))[0]


@router.put("/items/{item_id}")
async def update_item(item_id: int, data: ItemIn, db: DB) -> ItemOut:
    item = await _get(db, Item, item_id)
    await _validate_item(db, data, current_url=item.url)
    old_price = item.current_price
    if data.is_active and not item.is_active:
        item.consecutive_failures = 0
        if item.error_type == "auto_deactivated":
            item.last_error = item.error_type = None
    _apply_fields(item, data.model_dump())

    if data.current_price is not None and data.current_price != old_price:
        item.current_price_confidence = None
        db.add(
            PriceHistory(
                item_id=item.id,
                timestamp=utcnow(),
                price=data.current_price,
                in_stock=data.in_stock,
                extraction_method="manual",
            )
        )
        settings = await app_settings.load(db)
        await db.flush()
        await analytics.refresh_item_summary(db, item.id, settings.confidence_threshold_price)

    await sync_item_tags(db, item, data.tags)
    item.page_fingerprint = None
    await db.commit()
    item = await _get(db, Item, item_id)
    events.bus.publish("item.updated", {"id": item.id})
    return (await _items_out(db, [item]))[0]


@router.delete("/items/{item_id}", status_code=204)
async def delete_item(item_id: int, db: DB) -> None:
    item = await _get(db, Item, item_id)
    await db.delete(item)
    await db.commit()
    checks._unlink_item_files(item_id)
    events.bus.publish("item.deleted", {"id": item_id})


@router.post("/items/bulk")
async def bulk_items(data: ItemBulk, db: DB) -> BulkResult:
    items = (await db.scalars(select(Item).where(Item.id.in_(data.ids)))).all()
    if not items:
        return BulkResult(count=0)
    if data.action == "set_profile" and data.notification_profile_id is not None:
        await _get(db, NotificationProfile, data.notification_profile_id)
    if data.action == "set_product" and data.product_id is not None:
        await _get(db, Product, data.product_id)

    for item in items:
        if data.action == "delete":
            iid = item.id
            await db.delete(item)
            checks._unlink_item_files(iid)
        else:
            _apply_item_bulk_action(item, data)
            if data.action in {"tag", "untag"}:
                await sync_item_tags(db, item, item.tags)

    await db.commit()
    events.bus.publish("item.updated", {"ids": [item.id for item in items]})
    return BulkResult(count=len(items))


def _apply_item_bulk_action(item: Item, data: ItemBulk) -> None:
    if data.action == "pause":
        item.is_active = False
    elif data.action == "resume":
        item.is_active = True
        item.consecutive_failures = 0
        if item.error_type == "auto_deactivated":
            item.last_error = item.error_type = None
    elif data.action == "set_profile":
        item.notification_profile_id = data.notification_profile_id
    elif data.action == "set_product":
        item.product_id = data.product_id
    elif data.action == "tag" and data.tag:
        existing = [t.strip() for t in (item.tags or "").split(",") if t.strip()]
        if data.tag not in existing:
            existing.append(data.tag)
        item.tags = ", ".join(existing) or None
    elif data.action == "untag" and data.tag:
        existing = [t.strip() for t in (item.tags or "").split(",") if t.strip() and t.strip() != data.tag]
        item.tags = ", ".join(existing) or None


@router.post("/items/check-all")
async def check_all_items(db: DB) -> dict:
    """Check every active item except those checked in the last few minutes, so repeated clicks cost nothing."""
    cutoff = utcnow() - checks.CHECK_ALL_SKIPS_RECENT
    claimed = await checks.claim(db, checked_before=cutoff)
    checks.enqueue(claimed)
    recent = await db.scalar(
        select(func.count()).select_from(Item).where(Item.is_active.is_(True), Item.last_checked >= cutoff)
    )
    return {"queued": len(claimed), "recently_checked": recent}


@router.post("/items/{item_id}/check")
async def check_item(item_id: int, db: DB) -> dict:
    await _get(db, Item, item_id)
    claimed = await checks.claim(db, [item_id], active_only=False)
    checks.enqueue(claimed, force_ai=True)
    return {"queued": bool(claimed)}


@router.get("/items/{item_id}/analytics")
async def item_analytics(
    item_id: int,
    db: DB,
    days: Annotated[int | None, Query(ge=1)] = None,
    std_dev_threshold: Annotated[float | None, Query(gt=0)] = None,
) -> Analytics:
    item = await _get(db, Item, item_id)
    return Analytics.model_validate(await analytics.item_analytics(db, item, days, std_dev_threshold))


# Tags & Products


@router.get("/tags")
async def list_tags(db: DB) -> list[TagOut]:
    rows = (
        await db.execute(
            select(Tag.name, func.count(ItemTag.item_id))
            .join(ItemTag, ItemTag.tag_id == Tag.id)
            .group_by(Tag.id, Tag.name)
            .order_by(Tag.name)
        )
    ).all()
    return [TagOut(name=name, count=int(count)) for name, count in rows]


async def _products_out(db: AsyncSession, products: list[Product]) -> list[ProductOut]:
    if not products:
        return []
    product_ids = [p.id for p in products]
    items = (await db.scalars(select(Item).where(Item.product_id.in_(product_ids)))).all()
    rates = await fx.get_rates(db, fetch_if_stale=False)
    by_product: dict[int, list[Item]] = {pid: [] for pid in product_ids}
    for item in items:
        if item.product_id is not None:
            by_product.setdefault(item.product_id, []).append(item)

    out: list[ProductOut] = []
    for product in products:
        linked = by_product.get(product.id, [])
        target_cur = product.currency or (linked[0].currency if linked else None) or "USD"
        best_price: float | None = None
        best_item: Item | None = None
        for item in linked:
            if item.current_price is None:
                continue
            converted = fx.convert(
                float(item.current_price), item.currency or ai.infer_currency(item.url), target_cur, rates
            )
            if best_price is None or converted < best_price:
                best_price, best_item = converted, item

        known_stocks = [i.in_stock for i in linked if i.in_stock is not None]
        out.append(
            ProductOut(
                id=product.id,
                name=product.name,
                description=product.description,
                target_price=product.target_price,
                currency=product.currency,
                created_at=product.created_at,
                item_ids=[i.id for i in linked],
                best_price=best_price,
                best_item_id=best_item.id if best_item else None,
                best_store=(urlparse(best_item.url).hostname or best_item.url) if best_item else None,
                best_currency=target_cur if best_item else None,
                in_stock_any=any(known_stocks) if known_stocks else None,
            )
        )
    return out


@router.get("/products")
async def list_products(db: DB) -> list[ProductOut]:
    return await _products_out(db, list((await db.scalars(select(Product).order_by(Product.name))).all()))


@router.post("/products", status_code=201)
async def create_product(data: ProductIn, db: DB) -> ProductOut:
    product = Product(**data.model_dump())
    db.add(product)
    await db.commit()
    return (await _products_out(db, [await _get(db, Product, product.id)]))[0]


@router.put("/products/{product_id}")
async def update_product(product_id: int, data: ProductIn, db: DB) -> ProductOut:
    product = await _get(db, Product, product_id)
    _apply_fields(product, data.model_dump())
    await db.commit()
    return (await _products_out(db, [await _get(db, Product, product_id)]))[0]


@router.delete("/products/{product_id}", status_code=204)
async def delete_product(product_id: int, db: DB) -> None:
    product = await _get(db, Product, product_id)
    await db.delete(product)
    await db.commit()


# Price history


def _history_conditions(item_id: int, filters: HistoryFilters) -> list:
    conditions: list = [PriceHistory.item_id == item_id]
    if filters.min_price is not None:
        conditions.append(PriceHistory.price >= filters.min_price)
    if filters.max_price is not None:
        conditions.append(PriceHistory.price <= filters.max_price)
    if filters.stock:
        conditions.append(PriceHistory.in_stock.is_({"in": True, "out": False, "unknown": None}[filters.stock]))
    if filters.min_confidence is not None:
        conditions.append(PriceHistory.price_confidence >= filters.min_confidence)
    if filters.confidence_below is not None:
        conditions.append(PriceHistory.price_confidence < filters.confidence_below)
    return conditions


def _manual_values(data: HistoryUpdate) -> dict:
    """Column values for a correction by hand. A corrected reading has no AI confidence, so it counts as trusted."""
    values: dict[Any, Any] = {}
    if data.price is not None:
        values |= {
            PriceHistory.price: data.price,
            PriceHistory.price_confidence: None,
            PriceHistory.price_high: case((PriceHistory.price_high > data.price, PriceHistory.price_high)),
            PriceHistory.regular_price: case((PriceHistory.regular_price > data.price, PriceHistory.regular_price)),
        }
    if data.sets_stock:
        values |= {PriceHistory.in_stock: data.in_stock, PriceHistory.in_stock_confidence: None}
    return values


def _history_out(record: PriceHistory) -> HistoryOut:
    out = HistoryOut.model_validate(record)
    if record.screenshot_file:
        out.screenshot_url = f"/screenshots/history/{record.screenshot_file}"
    return out


@router.get("/items/{item_id}/history")
async def item_history(item_id: int, query: Annotated[HistoryQuery, Query()], db: DB) -> HistoryPage:
    await _get(db, Item, item_id)
    conditions = _history_conditions(item_id, query)
    total = int(await db.scalar(select(func.count()).select_from(PriceHistory).where(*conditions)) or 0)
    records = await db.scalars(
        select(PriceHistory)
        .where(*conditions)
        .order_by(PriceHistory.timestamp.desc())
        .offset((query.page - 1) * query.size)
        .limit(query.size)
    )
    return HistoryPage(items=[_history_out(r) for r in records.all()], total=total, page=query.page, size=query.size)


@router.post("/items/{item_id}/history/bulk")
async def bulk_history(item_id: int, data: HistoryBulk, db: DB) -> BulkResult:
    await _get(db, Item, item_id)
    if data.filters is not None:
        conditions = _history_conditions(item_id, data.filters)
        if data.exclude_ids:
            conditions.append(PriceHistory.id.not_in(data.exclude_ids))
    else:
        assert data.ids is not None
        conditions = [PriceHistory.item_id == item_id, PriceHistory.id.in_(data.ids)]
    stmt = (
        delete(PriceHistory).where(*conditions)
        if data.action == "delete"
        else update(PriceHistory).where(*conditions).values(_manual_values(data))
    )
    result = await db.execute(stmt)
    await _sync_latest(db, item_id)
    return BulkResult(count=int(getattr(result, "rowcount", 0) or 0))


@router.put("/history/{record_id}")
async def update_history(record_id: int, data: HistoryUpdate, db: DB) -> dict:
    record = await _get(db, PriceHistory, record_id)
    if values := _manual_values(data):
        await db.execute(update(PriceHistory).where(PriceHistory.id == record_id).values(values))
    await _sync_latest(db, record.item_id)
    return {"ok": True}


@router.delete("/history/{record_id}", status_code=204)
async def delete_history(record_id: int, db: DB) -> None:
    record = await _get(db, PriceHistory, record_id)
    await db.delete(record)
    await _sync_latest(db, record.item_id)


async def _sync_latest(db: AsyncSession, item_id: int) -> None:
    """Keep the item's current price, stock, confidences, and deal summaries in line with its newest history."""
    await db.flush()
    latest = await db.scalar(
        select(PriceHistory).where(PriceHistory.item_id == item_id).order_by(PriceHistory.timestamp.desc()).limit(1)
    )
    await db.execute(
        update(Item)
        .where(Item.id == item_id)
        .values(
            {
                field: latest and getattr(latest, field)
                for field in ("price_high", "regular_price", "promotion", "in_stock", "in_stock_confidence")
            }
            | {"current_price": latest and latest.price, "current_price_confidence": latest and latest.price_confidence}
        )
    )
    settings = await app_settings.load(db)
    await analytics.refresh_item_summary(db, item_id, settings.confidence_threshold_price)
    await db.commit()


# Settings, Telemetry, FX, Export/Import & Jobs


@router.get("/settings")
async def get_settings(db: DB) -> dict[str, Any]:
    return app_settings.public(await app_settings.load(db))


@router.put("/settings")
async def update_settings(changes: dict[str, Any], db: DB) -> dict[str, Any]:
    try:
        saved = await app_settings.save(db, changes)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from None
    return app_settings.public(saved)


@router.post("/settings/test-ai")
async def test_ai(data: AITest, db: DB) -> AITestResult:
    """Run one extraction for an item with the given (possibly unsaved) settings, as a real check would."""
    item = await _get(db, Item, data.item_id)
    try:
        settings = app_settings.merge(await app_settings.load(db), data.settings)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from None

    saved_shot = next(
        (p for p in (checks.screenshot_file(item.id), checks.legacy_screenshot_file(item.id)) if p.exists()), None
    )
    page_text = None
    if saved_shot is not None and not settings.text_context_enabled:
        screenshot = await asyncio.to_thread(saved_shot.read_bytes)
    else:
        try:
            capture = await scraper.capture(
                item.url,
                selector=item.selector,
                scroll_pixels=settings.smart_scroll_pixels if settings.smart_scroll_enabled else 0,
                timeout_ms=settings.scraper_timeout,
            )
        except scraper.ScrapeError as exc:
            raise HTTPException(502, f"Couldn't load the page: {exc}") from None
        screenshot = capture.screenshot
        if settings.text_context_enabled:
            page_text = capture.text[: settings.text_context_length]

    started = time.monotonic()
    try:
        reply = await ai.ask(
            screenshot,
            settings,
            url=item.url,
            page_text=page_text,
            custom_prompt=item.custom_prompt,
            last_price=item.current_price,
            item_name=item.name,
            crop_box=ai.parse_crop_box(item.crop_box),
        )
    except Exception as exc:
        raise HTTPException(502, f"The model call failed: {checks.describe(exc)}") from None
    seconds = round(time.monotonic() - started, 1)
    try:
        return AITestResult(seconds=seconds, reply=reply, extraction=ai.parse_response(reply).model_dump(), error=None)
    except ai.ExtractionError as exc:
        return AITestResult(seconds=seconds, reply=reply, extraction=None, error=str(exc))


@router.post("/forecasts/refresh")
async def refresh_forecasts() -> dict:
    if forecast.is_running():
        return {"started": False}
    checks.spawn(forecast.forecast_all())
    return {"started": True}


@router.get("/fx-rates")
async def get_fx_rates(db: DB) -> FXRatesOut:
    return FXRatesOut(base="USD", rates=await fx.get_rates(db, fetch_if_stale=False))


@router.get("/stats/ai")
async def ai_stats(db: DB) -> AIStatsOut:
    totals = (
        await db.execute(
            select(
                func.coalesce(func.sum(Item.ai_calls), 0),
                func.coalesce(func.sum(Item.ai_skips), 0),
                func.coalesce(func.sum(Item.ai_input_tokens), 0),
                func.coalesce(func.sum(Item.ai_output_tokens), 0),
                func.coalesce(func.sum(Item.ai_cost_usd), 0.0),
            )
        )
    ).one()
    http_fast = int(
        await db.scalar(
            select(func.count(PriceHistory.id)).where(
                PriceHistory.extraction_method.in_(["json_ld", "opengraph", "microdata", "selector"])
            )
        )
        or 0
    )
    model_rows = (
        await db.execute(
            select(
                func.coalesce(PriceHistory.ai_provider, "unknown"),
                func.coalesce(PriceHistory.ai_model, "unknown"),
                func.count(PriceHistory.id),
                func.coalesce(func.sum(PriceHistory.input_tokens), 0),
                func.coalesce(func.sum(PriceHistory.output_tokens), 0),
                func.coalesce(func.sum(PriceHistory.cost_usd), 0.0),
            )
            .where(PriceHistory.ai_model.is_not(None))
            .group_by(PriceHistory.ai_provider, PriceHistory.ai_model)
            .order_by(func.count(PriceHistory.id).desc())
        )
    ).all()
    return AIStatsOut(
        total_calls=int(totals[0] or 0),
        total_skips=int(totals[1] or 0),
        http_fast_path=http_fast,
        input_tokens=int(totals[2] or 0),
        output_tokens=int(totals[3] or 0),
        total_cost_usd=round(float(totals[4] or 0.0), 6),
        by_model=[
            AIModelStats(
                provider=str(p),
                model=str(m),
                calls=int(c),
                input_tokens=int(it or 0),
                output_tokens=int(ot or 0),
                cost_usd=round(float(cost or 0.0), 6),
            )
            for p, m, c, it, ot, cost in model_rows
        ],
    )


def _export_csv(items: list[Item]) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "url",
            "name",
            "currency",
            "target_price",
            "check_interval_minutes",
            "tags",
            "selector",
            "extraction_mode",
            "is_active",
            "current_price",
            "in_stock",
        ]
    )
    for item in items:
        writer.writerow(
            [
                item.url,
                item.name or "",
                item.currency or "",
                "" if item.target_price is None else item.target_price,
                "" if item.check_interval_minutes is None else item.check_interval_minutes,
                item.tags or "",
                item.selector or "",
                item.extraction_mode,
                str(item.is_active).lower(),
                "" if item.current_price is None else item.current_price,
                "" if item.in_stock is None else str(item.in_stock).lower(),
            ]
        )
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="pricecious-items.csv"'},
    )


@router.get("/export")
async def export_data(db: DB, format: Annotated[Literal["json", "csv"], Query()] = "json") -> Response:
    items = list((await db.scalars(select(Item).order_by(Item.id))).all())
    if format == "csv":
        return _export_csv(items)

    histories = list((await db.scalars(select(PriceHistory).order_by(PriceHistory.timestamp))).all())
    by_item: dict[int, list[dict[str, Any]]] = {}
    for h in histories:
        by_item.setdefault(h.item_id, []).append(
            {
                "timestamp": h.timestamp.isoformat(),
                "price": h.price,
                "price_confidence": h.price_confidence,
                "price_high": h.price_high,
                "regular_price": h.regular_price,
                "promotion": h.promotion,
                "in_stock": h.in_stock,
                "in_stock_confidence": h.in_stock_confidence,
                "extraction_method": h.extraction_method,
            }
        )
    products = [
        {"name": p.name, "description": p.description, "target_price": p.target_price, "currency": p.currency}
        for p in (await db.scalars(select(Product).order_by(Product.id))).all()
    ]
    payload = {
        "version": 2,
        "exported_at": utcnow().isoformat(),
        "products": products,
        "items": [
            {
                "url": i.url,
                "name": i.name,
                "currency": i.currency,
                "selector": i.selector,
                "target_price": i.target_price,
                "check_interval_minutes": i.check_interval_minutes,
                "tags": i.tags,
                "description": i.description,
                "custom_prompt": i.custom_prompt,
                "extraction_mode": i.extraction_mode,
                "is_active": i.is_active,
                "history": by_item.get(i.id, []),
            }
            for i in items
        ],
    }
    return Response(
        content=json.dumps(payload, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="pricecious-export.json"'},
    )


def _parse_csv_import(raw_csv: str) -> tuple[list[ImportItemIn], list[str]]:
    parsed, errors = [], []
    for idx, row in enumerate(csv.DictReader(io.StringIO(raw_csv.strip())), start=2):
        try:
            raw_mode = (row.get("extraction_mode") or "auto").strip().lower()
            if raw_mode not in _VALID_MODES:
                raise ValueError(f"Unsupported extraction_mode: {raw_mode}")
            parsed.append(
                ImportItemIn(
                    url=row.get("url") or "",
                    name=row.get("name"),
                    currency=row.get("currency"),
                    selector=row.get("selector"),
                    target_price=float(row["target_price"]) if row.get("target_price") else None,
                    check_interval_minutes=int(row["check_interval_minutes"])
                    if row.get("check_interval_minutes")
                    else None,
                    tags=row.get("tags"),
                    extraction_mode=_VALID_MODES[raw_mode],
                    is_active=str(row.get("is_active", "true")).lower() != "false",
                )
            )
        except Exception as exc:
            errors.append(f"Row {idx}: {exc}")
    return parsed, errors


@router.post("/import")
async def import_data(data: ImportPayload, db: DB) -> ImportResult:
    entries, errors = list(data.items), []
    if data.csv:
        csv_items, csv_errors = _parse_csv_import(data.csv)
        entries.extend(csv_items)
        errors.extend(csv_errors)

    existing_urls = set((await db.scalars(select(Item.url))).all())
    settings = await app_settings.load(db)
    created = skipped = 0

    for entry in entries:
        if entry.url in existing_urls:
            skipped += 1
            continue
        try:
            await validate_url_async(entry.url)
        except UnsafeURLError as exc:
            errors.append(f"{entry.url}: {exc}")
            continue

        item = Item(**entry.model_dump(exclude={"history"}))
        db.add(item)
        await db.flush()
        await sync_item_tags(db, item, entry.tags)

        for hist in entry.history:
            if (price := hist.get("price")) is None:
                continue
            ts_raw = hist.get("timestamp")
            db.add(
                PriceHistory(
                    item_id=item.id,
                    timestamp=datetime.fromisoformat(ts_raw) if isinstance(ts_raw, str) else utcnow(),
                    price=float(price),
                    price_confidence=hist.get("price_confidence"),
                    price_high=hist.get("price_high"),
                    regular_price=hist.get("regular_price"),
                    promotion=hist.get("promotion"),
                    in_stock=hist.get("in_stock"),
                    in_stock_confidence=hist.get("in_stock_confidence"),
                    extraction_method=hist.get("extraction_method") or "import",
                )
            )
        if entry.history:
            latest = max(entry.history, key=lambda h: str(h.get("timestamp", "")))
            if latest.get("price") is not None:
                item.current_price, item.in_stock = float(latest["price"]), latest.get("in_stock")
            await db.flush()
            await analytics.refresh_item_summary(db, item.id, settings.confidence_threshold_price)

        existing_urls.add(entry.url)
        created += 1

    await db.commit()
    if created:
        events.bus.publish("item.created", {"count": created})
    return ImportResult(created=created, skipped=skipped, errors=errors)


# Notification profiles & logs


@router.get("/notifications")
async def list_notifications(
    db: DB,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    item_id: Annotated[int | None, Query()] = None,
) -> list[NotificationLogOut]:
    query = select(NotificationLog).order_by(NotificationLog.created_at.desc()).limit(limit)
    if item_id is not None:
        query = query.where(NotificationLog.item_id == item_id)
    return [NotificationLogOut.model_validate(r) for r in (await db.scalars(query)).all()]


@router.get("/notification-profiles")
async def list_profiles(db: DB) -> list[ProfileOut]:
    return [
        ProfileOut.model_validate(p)
        for p in await db.scalars(select(NotificationProfile).order_by(NotificationProfile.name))
    ]


@router.post("/notification-profiles", status_code=201)
async def create_profile(data: ProfileIn, db: DB) -> ProfileOut:
    profile = NotificationProfile()
    await _save_profile(db, profile, data)
    return ProfileOut.model_validate(profile)


@router.put("/notification-profiles/{profile_id}")
async def update_profile(profile_id: int, data: ProfileIn, db: DB) -> ProfileOut:
    profile = await _get(db, NotificationProfile, profile_id)
    if data.apprise_url == notify.mask(profile.apprise_url):
        data.apprise_url = security.decrypt_secret(profile.apprise_url)
    await _save_profile(db, profile, data)
    return ProfileOut.model_validate(profile)


async def _save_profile(db: AsyncSession, profile: NotificationProfile, data: ProfileIn) -> None:
    if not notify.is_valid_url(data.apprise_url):
        raise HTTPException(422, "Not a valid Apprise URL")
    if data.is_default:
        await db.execute(update(NotificationProfile).values(is_default=False))
    payload = data.model_dump() | {"apprise_url": security.encrypt_secret(data.apprise_url)}
    _apply_fields(profile, payload)
    db.add(profile)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, f"A profile named '{data.name}' already exists") from None


@router.delete("/notification-profiles/{profile_id}", status_code=204)
async def delete_profile(profile_id: int, db: DB) -> None:
    profile = await _get(db, NotificationProfile, profile_id)
    await db.execute(
        update(Item).where(Item.notification_profile_id == profile_id).values(notification_profile_id=None)
    )
    await db.delete(profile)
    await db.commit()


@router.post("/notification-profiles/test", status_code=204)
async def test_notification(data: NotificationTest) -> Response:
    return await _send_test(data.apprise_url)


@router.post("/notification-profiles/{profile_id}/test", status_code=204)
async def test_saved_notification(profile_id: int, db: DB) -> Response:
    profile = await _get(db, NotificationProfile, profile_id)
    return await _send_test(security.decrypt_secret(profile.apprise_url))


async def _send_test(url: str) -> Response:
    if not await notify.send(url, "Pricecious test", "Notifications are working."):
        raise HTTPException(502, "The notification could not be delivered; check the Apprise URL")
    return Response(status_code=204)
