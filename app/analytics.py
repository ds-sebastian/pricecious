"""Price history analytics, deal detection, summary maintenance, and sparklines."""

import statistics
from collections.abc import Sequence
from datetime import datetime, timedelta
from operator import attrgetter
from statistics import fmean, pstdev
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import utcnow
from app.models import Item, PriceForecast, PriceHistory

CHART_POINTS = 150
# "Lowest price seen" means little until an item has some history behind it.
LOW_MIN_HISTORY = timedelta(days=14)
LOW_WINDOW = timedelta(days=90)
by_price = attrgetter("price")


async def item_analytics(db: AsyncSession, item: Item, days: int | None, sigma: float | None) -> dict:
    from app import forecast

    query = select(PriceHistory.timestamp, PriceHistory.price, PriceHistory.in_stock).where(
        PriceHistory.item_id == item.id
    )
    if days:
        query = query.where(PriceHistory.timestamp >= utcnow() - timedelta(days=days))
    rows = (await db.execute(query.order_by(PriceHistory.timestamp))).all()
    forecasts = (
        await db.scalars(
            select(PriceForecast).where(PriceForecast.item_id == item.id).order_by(PriceForecast.forecast_date)
        )
    ).all()

    result: dict = {
        "stats": None,
        "history": [],
        "annotations": [],
        "forecast": [
            {
                "timestamp": f.forecast_date,
                "price": float(f.predicted_price),
                "lower": float(f.yhat_lower),
                "upper": float(f.yhat_upper),
            }
            for f in forecasts
        ],
        "sale_insights": None,
    }
    if not rows:
        return result

    prices = [float(row.price) for row in rows]
    mean, std = fmean(prices), pstdev(prices)
    result["stats"] = {
        "latest": prices[-1],
        "min": min(prices),
        "max": max(prices),
        "avg": mean,
        "std_dev": std,
        "change_24h": _change_since(rows, utcnow() - timedelta(days=1)),
    }
    result["sale_insights"] = forecast.compute_sale_insights([r.timestamp for r in rows], prices)

    filtered: Sequence[Any] = rows
    if sigma and std:
        filtered = [row for row in rows if abs(float(row.price) - mean) <= sigma * std]
    result["history"] = _downsample(filtered)
    result["annotations"] = _annotations(filtered)
    return result


def _change_since(rows: Sequence[Any], since: datetime) -> float | None:
    before = [float(row.price) for row in rows if row.timestamp <= since]
    if not before or not before[-1]:
        return None
    return (float(rows[-1].price) - before[-1]) / before[-1] * 100


def _downsample(rows: Sequence[Any]) -> list[dict]:
    """Thin the history to about CHART_POINTS buckets, keeping each bucket's first, last, lowest and highest
    reading. Unlike averaging, this never plots a price that wasn't seen, and it keeps spikes and dips visible."""
    if not rows:
        return []
    start = rows[0].timestamp
    step = max((rows[-1].timestamp - start).total_seconds() / CHART_POINTS, 60)
    buckets: dict[int, list] = {}
    for row in rows:
        buckets.setdefault(int((row.timestamp - start).total_seconds() // step), []).append(row)
    kept: list = []
    for bucket in buckets.values():
        extremes = {bucket[0], min(bucket, key=by_price), max(bucket, key=by_price), bucket[-1]}
        kept.extend(sorted(extremes, key=attrgetter("timestamp")))
    return [{"timestamp": row.timestamp, "price": float(row.price), "in_stock": row.in_stock} for row in kept]


def _annotations(rows: Sequence[Any]) -> list[dict]:
    if not rows:
        return []
    lowest = min(rows, key=by_price)
    highest = max(rows, key=by_price)
    notes = [{"type": "min", "timestamp": lowest.timestamp, "price": float(lowest.price)}]
    if highest.price != lowest.price:
        notes.append({"type": "max", "timestamp": highest.timestamp, "price": float(highest.price)})
    previous = None
    for row in rows:
        if row.in_stock is None:
            continue
        if previous is not None and row.in_stock != previous:
            kind = "restocked" if row.in_stock else "out_of_stock"
            notes.append({"type": kind, "timestamp": row.timestamp, "price": float(row.price)})
        previous = row.in_stock
    return notes


def _trusted(threshold: float):
    """Readings confident enough to have been applied (or entered by hand); misreads mustn't set records."""
    return or_(PriceHistory.price_confidence.is_(None), PriceHistory.price_confidence >= threshold)


async def previous_low(db: AsyncSession, item_id: int, threshold: float) -> float | None:
    """The lowest trusted price so far, once the item has been tracked long enough for that to be meaningful."""
    low, first = (
        await db.execute(
            select(func.min(PriceHistory.price), func.min(PriceHistory.timestamp)).where(
                PriceHistory.item_id == item_id, _trusted(threshold)
            )
        )
    ).one()
    return float(low) if low is not None and first is not None and utcnow() - first >= LOW_MIN_HISTORY else None


async def median_recent_price(db: AsyncSession, item_id: int, threshold: float, days: int = 90) -> float | None:
    cutoff = utcnow() - timedelta(days=days)
    prices = (
        await db.scalars(
            select(PriceHistory.price).where(
                PriceHistory.item_id == item_id,
                PriceHistory.timestamp >= cutoff,
                _trusted(threshold),
            )
        )
    ).all()
    return float(statistics.median(prices)) if prices else None


async def refresh_item_summary(db: AsyncSession, item_id: int, threshold: float) -> None:
    """Update denormalized deal summary columns on Item so GET /api/items is O(1)."""
    now = utcnow()
    cutoff = now - LOW_WINDOW
    recent = case((PriceHistory.timestamp >= cutoff, PriceHistory.price))
    row = (
        await db.execute(
            select(
                func.min(PriceHistory.timestamp).label("first"),
                func.min(PriceHistory.price).label("low"),
                func.max(PriceHistory.price).label("high"),
                func.min(recent).label("recent_low"),
                func.max(recent).label("recent_high"),
            ).where(PriceHistory.item_id == item_id, _trusted(threshold))
        )
    ).one()

    item = await db.get(Item, item_id)
    if item is None:
        return
    item.first_recorded_at = row.first
    item.min_price_all = float(row.low) if row.low is not None else None
    item.max_price_all = float(row.high) if row.high is not None else None
    item.min_price_90d = float(row.recent_low) if row.recent_low is not None else None
    item.max_price_90d = float(row.recent_high) if row.recent_high is not None else None


def deals_from_item(item: Item, now: datetime | None = None) -> str | None:
    if item.current_price is None or item.first_recorded_at is None:
        return None
    now = now or utcnow()
    cutoff = now - LOW_WINDOW
    price = float(item.current_price)
    if (
        item.min_price_all is not None
        and item.max_price_all is not None
        and now - item.first_recorded_at >= LOW_MIN_HISTORY
        and price <= float(item.min_price_all) < float(item.max_price_all)
    ):
        return "lowest_seen"
    if (
        item.first_recorded_at <= cutoff
        and item.min_price_90d is not None
        and item.max_price_90d is not None
        and price <= float(item.min_price_90d) < float(item.max_price_90d)
    ):
        return "lowest_90d"
    return None


async def deals(db: AsyncSession, items: list[Item], threshold: float) -> dict[int, str]:
    """Items whose current price is the lowest seen ("lowest_seen") or lowest in LOW_WINDOW ("lowest_90d").

    Uses denormalized summary fields on Item when populated, falling back to SQL aggregation otherwise.
    """
    if not items:
        return {}

    now = utcnow()
    found: dict[int, str] = {}
    fallback_items: list[Item] = []

    for item in items:
        if item.first_recorded_at is not None:
            if deal := deals_from_item(item, now):
                found[item.id] = deal
        else:
            fallback_items.append(item)

    if not fallback_items:
        return found

    cutoff = now - LOW_WINDOW
    recent = case((PriceHistory.timestamp >= cutoff, PriceHistory.price))
    rows = await db.execute(
        select(
            PriceHistory.item_id,
            func.min(PriceHistory.timestamp).label("first"),
            func.min(PriceHistory.price).label("low"),
            func.max(PriceHistory.price).label("high"),
            func.min(recent).label("recent_low"),
            func.max(recent).label("recent_high"),
        )
        .where(PriceHistory.item_id.in_([item.id for item in fallback_items]), _trusted(threshold))
        .group_by(PriceHistory.item_id)
    )
    current = {item.id: item.current_price for item in fallback_items}
    for row in rows:
        price = current[row.item_id]
        if price is None or row.first is None:
            continue
        if now - row.first >= LOW_MIN_HISTORY and price <= float(row.low) < float(row.high):
            found[row.item_id] = "lowest_seen"
        elif (
            row.first <= cutoff
            and row.recent_low is not None
            and price <= float(row.recent_low) < float(row.recent_high)
        ):
            found[row.item_id] = "lowest_90d"
    return found


async def sparklines(
    db: AsyncSession,
    item_ids: list[int],
    threshold: float,
    *,
    days: int = 30,
    max_points: int = 20,
) -> dict[int, list[float]]:
    """Return compact recent price lists per item in one query for card sparklines."""
    if not item_ids:
        return {}
    cutoff = utcnow() - timedelta(days=days)
    rows = (
        await db.execute(
            select(PriceHistory.item_id, PriceHistory.price)
            .where(
                PriceHistory.item_id.in_(item_ids),
                PriceHistory.timestamp >= cutoff,
                _trusted(threshold),
            )
            .order_by(PriceHistory.item_id, PriceHistory.timestamp)
        )
    ).all()

    grouped: dict[int, list[float]] = {}
    for item_id, price in rows:
        grouped.setdefault(item_id, []).append(float(price))

    out: dict[int, list[float]] = {}
    for item_id, series in grouped.items():
        if len(series) <= max_points:
            out[item_id] = series
        else:
            step = (len(series) - 1) / (max_points - 1)
            out[item_id] = [series[round(i * step)] for i in range(max_points)]
    return out
