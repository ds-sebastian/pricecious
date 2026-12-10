from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app import forecast
from app.models import Item, PriceForecast, PriceHistory, Setting


async def test_forecast_item_replaces_previous_forecast(db):
    item = Item(url="https://example.com", name="Widget")
    db.add(item)
    await db.flush()
    start = datetime(2025, 1, 1, tzinfo=UTC)
    db.add_all(
        PriceHistory(item_id=item.id, timestamp=start + timedelta(days=d), price=100 + d % 5, price_confidence=0.9)
        for d in range(60)
    )
    db.add(PriceForecast(item_id=item.id, forecast_date=start, predicted_price=1, yhat_lower=1, yhat_upper=1))
    await db.commit()

    await forecast.forecast_item(item.id)

    rows = (await db.scalars(select(PriceForecast).order_by(PriceForecast.forecast_date))).all()
    assert len(rows) == 5  # horizon is capped at a tenth of the 59-day history span
    assert rows[0].forecast_date > start + timedelta(days=59)
    assert all(row.yhat_lower <= row.predicted_price <= row.yhat_upper for row in rows)


async def test_forecast_excludes_low_confidence_misreads(db):
    item = Item(url="https://example.com", name="Widget")
    db.add(item)
    await db.flush()
    start = datetime(2025, 1, 1, tzinfo=UTC)
    for d in range(30):
        db.add(PriceHistory(item_id=item.id, timestamp=start + timedelta(days=d), price=100.0, price_confidence=0.9))
    # Wild misreads with low confidence must be ignored by the forecaster.
    db.add(PriceHistory(item_id=item.id, timestamp=start + timedelta(days=30), price=99999.0, price_confidence=0.1))
    await db.commit()

    await forecast.forecast_item(item.id)

    rows = (await db.scalars(select(PriceForecast).order_by(PriceForecast.forecast_date))).all()
    assert rows
    assert all(95.0 <= row.predicted_price <= 105.0 for row in rows)


async def test_short_history_is_not_forecast(db):
    item = Item(url="https://example.com", name="Widget")
    db.add(item)
    await db.flush()
    db.add(PriceHistory(item_id=item.id, price=1))
    await db.commit()

    await forecast.forecast_item(item.id)

    assert (await db.scalars(select(PriceForecast))).all() == []


async def test_forecast_all_persists_last_run_timestamp(db):
    item = Item(url="https://example.com", name="Widget")
    db.add(item)
    await db.commit()

    await forecast.forecast_all()

    meta = await db.scalar(select(Setting.value).where(Setting.key == "_last_forecast_at"))
    assert meta is not None


def test_compute_sale_insights():
    start = datetime(2025, 1, 1, tzinfo=UTC)
    timestamps = [start + timedelta(days=d) for d in range(60)]
    # Regular $100 with two week-long sales down to $75
    prices = [75.0 if (10 <= d <= 14 or 40 <= d <= 44) else 100.0 for d in range(60)]

    insights = forecast.compute_sale_insights(timestamps, prices)
    assert insights is not None
    assert insights["median_price"] == 100.0
    assert insights["typical_sale_price"] == 75.0
    assert insights["sale_frequency_days"] == 30.0
    assert insights["drop_probability_30d"] is not None
    assert insights["drop_probability_30d"] > 0.5
