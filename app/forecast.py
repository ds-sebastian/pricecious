"""Lightweight pure-Python retail price forecasting and sale pattern insights."""

import asyncio
import logging
import math
import statistics
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import delete, select

from app import analytics, database
from app import settings as app_settings
from app.database import utcnow
from app.models import Item, PriceForecast, PriceHistory

logger = logging.getLogger(__name__)

MIN_POINTS = 14
HORIZON_DAYS = 30
_lock = asyncio.Lock()


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _daily_series(timestamps: list[datetime], prices: list[float]) -> tuple[list[date], list[float], datetime]:
    pairs = sorted((_as_utc(ts), float(p)) for ts, p in zip(timestamps, prices, strict=True))
    by_day: dict[date, float] = {}
    for ts, price in pairs:
        by_day[ts.date()] = price

    start_day = pairs[0][0].date()
    end_day = pairs[-1][0].date()
    days: list[date] = []
    daily: list[float] = []
    cur = start_day
    last_val = pairs[0][1]
    while cur <= end_day:
        if cur in by_day:
            last_val = by_day[cur]
        days.append(cur)
        daily.append(last_val)
        cur += timedelta(days=1)
    return days, daily, pairs[-1][0]


def _predict(timestamps: list[datetime], prices: list[float]) -> list[tuple[datetime, float, float, float]]:
    """Fit damped Holt's linear trend + weekly seasonality in pure Python."""
    days, daily, max_ts = _daily_series(timestamps, prices)
    span_days = max(0, (days[-1] - days[0]).days)
    horizon = min(HORIZON_DAYS, max(1, span_days // 10))

    n = len(daily)
    alpha = 0.30
    beta = 0.10
    phi = 0.85

    level = daily[0]
    trend = (daily[min(n - 1, 6)] - daily[0]) / max(1, min(n - 1, 6)) if n > 1 else 0.0
    residuals: list[float] = []

    for val in daily[1:]:
        forecast_1 = max(0.0, level + phi * trend)
        residuals.append(val - forecast_1)
        prev_level = level
        level = alpha * val + (1.0 - alpha) * (level + phi * trend)
        trend = beta * (level - prev_level) + (1.0 - beta) * phi * trend

    # Estimate damped day-of-week effect when at least 3 weeks of daily data exist.
    dow_offsets = [0.0] * 7
    if n >= 21:
        overall_mean = statistics.fmean(daily)
        buckets: list[list[float]] = [[] for _ in range(7)]
        for day, val in zip(days, daily, strict=True):
            buckets[day.weekday()].append(val - overall_mean)
        for idx, diffs in enumerate(buckets):
            if diffs:
                dow_offsets[idx] = 0.5 * statistics.fmean(diffs)

    sigma = statistics.pstdev(residuals) if len(residuals) >= 2 else 0.0
    if len(set(daily)) > 1:
        spread = statistics.pstdev(daily)
        sigma = max(sigma, spread * 0.15, 0.005 * max(level, 1.0))

    results: list[tuple[datetime, float, float, float]] = []
    phi_sum = 0.0
    for step in range(1, horizon + 1):
        phi_sum += phi**step
        target_ts = max_ts + timedelta(days=step)
        seasonal = dow_offsets[target_ts.weekday()] * (0.9**step)
        yhat = max(0.0, level + trend * phi_sum + seasonal)
        half_width = 1.28 * sigma * math.sqrt(step)
        lower = max(0.0, yhat - half_width)
        upper = max(yhat, yhat + half_width)
        results.append((target_ts, round(yhat, 2), round(lower, 2), round(upper, 2)))
    return results


def compute_sale_insights(timestamps: list[datetime], prices: list[float]) -> dict | None:
    """Summarize retail price behavior: median, typical sale price, cadence, and 30d drop likelihood."""
    if len(prices) < 5:
        return None
    ordered = sorted((_as_utc(ts), float(p)) for ts, p in zip(timestamps, prices, strict=True))
    vals = [p for _, p in ordered]
    median_price = round(statistics.median(vals), 2)
    sale_cutoff = median_price * 0.95
    sale_vals = [p for p in vals if p <= sale_cutoff]
    typical_sale_price = round(statistics.median(sale_vals), 2) if sale_vals else None

    episode_starts: list[datetime] = []
    in_sale = False
    for ts, p in ordered:
        if p <= sale_cutoff:
            if not in_sale:
                episode_starts.append(ts)
                in_sale = True
        else:
            in_sale = False

    sale_frequency_days: float | None = None
    if len(episode_starts) >= 2:
        gaps = [
            (episode_starts[i] - episode_starts[i - 1]).total_seconds() / 86400
            for i in range(1, len(episode_starts))
            if (episode_starts[i] - episode_starts[i - 1]).total_seconds() >= 86400
        ]
        if gaps:
            sale_frequency_days = round(statistics.median(gaps), 1)

    drop_probability_30d: float | None = None
    span_days = (ordered[-1][0] - ordered[0][0]).days
    if span_days >= 30:
        _days, daily, _ = _daily_series([t for t, _ in ordered], vals)
        if len(daily) >= 30:
            windows = len(daily) - 29
            below = sum(1 for v in daily[:30] if v <= sale_cutoff)
            hits = 1 if below > 0 else 0
            for idx in range(30, len(daily)):
                below += (daily[idx] <= sale_cutoff) - (daily[idx - 30] <= sale_cutoff)
                if below > 0:
                    hits += 1
            drop_probability_30d = round(hits / windows, 2)

    return {
        "median_price": median_price,
        "typical_sale_price": typical_sale_price,
        "sale_frequency_days": sale_frequency_days,
        "drop_probability_30d": drop_probability_30d,
    }


async def forecast_item(item_id: int) -> None:
    async with database.SessionLocal() as db:
        settings = await app_settings.load(db)
        rows = (
            await db.execute(
                select(PriceHistory.timestamp, PriceHistory.price)
                .where(PriceHistory.item_id == item_id, analytics._trusted(settings.confidence_threshold_price))
                .order_by(PriceHistory.timestamp)
            )
        ).all()
    if len(rows) < MIN_POINTS:
        return

    predictions = await asyncio.to_thread(_predict, [r.timestamp for r in rows], [float(r.price) for r in rows])
    async with database.SessionLocal() as db:
        await db.execute(delete(PriceForecast).where(PriceForecast.item_id == item_id))
        db.add_all(
            PriceForecast(item_id=item_id, forecast_date=dt, predicted_price=price, yhat_lower=low, yhat_upper=high)
            for dt, price, low, high in predictions
        )
        await db.commit()


def is_running() -> bool:
    return _lock.locked()


async def forecast_all() -> None:
    """Refresh forecasts for every active item, unless a run is already in progress."""
    if _lock.locked():
        return
    async with _lock:
        async with database.SessionLocal() as db:
            item_ids = (await db.scalars(select(Item.id).where(Item.is_active))).all()
        logger.info("Forecasting %d items", len(item_ids))
        for item_id in item_ids:
            try:
                await forecast_item(item_id)
            except Exception:
                logger.exception("Forecast failed for item %d", item_id)
        async with database.SessionLocal() as db:
            await app_settings.set_meta(db, "_last_forecast_at", utcnow().isoformat())
