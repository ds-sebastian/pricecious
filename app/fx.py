"""Daily FX currency rates (via Frankfurter/ECB) and conversion helpers."""

import logging
from datetime import timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import utcnow
from app.models import FXRate

logger = logging.getLogger(__name__)

FRANKFURTER_URL = "https://api.frankfurter.dev/v1/latest?base=USD"
STALE_AFTER = timedelta(hours=24)

# Fallback rates: 1 unit of currency = rate_to_usd USD.
DEFAULT_RATES_TO_USD: dict[str, float] = {
    "USD": 1.0,
    "EUR": 1.08,
    "GBP": 1.27,
    "CAD": 0.72,
    "AUD": 0.65,
    "JPY": 0.0066,
    "CHF": 1.13,
    "SEK": 0.095,
    "NOK": 0.092,
    "DKK": 0.145,
    "PLN": 0.25,
    "CZK": 0.043,
    "INR": 0.0118,
    "CNY": 0.138,
    "KRW": 0.00072,
    "BRL": 0.18,
    "MXN": 0.05,
    "NZD": 0.59,
    "SGD": 0.74,
    "HKD": 0.128,
    "TWD": 0.031,
    "ZAR": 0.055,
    "TRY": 0.029,
    "ILS": 0.27,
    "AED": 0.272,
    "SAR": 0.267,
}


async def refresh_rates(db: AsyncSession) -> dict[str, float]:
    """Fetch latest USD base rates from Frankfurter and persist rate_to_usd in fx_rates."""
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            response = await client.get(FRANKFURTER_URL)
            response.raise_for_status()
            payload = response.json()
        raw_rates = payload.get("rates") or {}
    except Exception as exc:
        logger.warning("Failed to refresh FX rates: %s", exc)
        return await get_rates(db, fetch_if_stale=False)

    now = utcnow()
    rates: dict[str, float] = {"USD": 1.0}
    for code, per_usd in raw_rates.items():
        if isinstance(code, str) and len(code) == 3 and isinstance(per_usd, (int, float)) and per_usd > 0:
            rates[code.upper()] = round(1.0 / float(per_usd), 8)

    for code, rate_to_usd in rates.items():
        await db.merge(FXRate(currency=code, rate_to_usd=rate_to_usd, updated_at=now))
    await db.commit()
    return DEFAULT_RATES_TO_USD | rates


async def get_rates(db: AsyncSession, *, fetch_if_stale: bool = False) -> dict[str, float]:
    rows = (await db.scalars(select(FXRate))).all()
    if not rows:
        if fetch_if_stale:
            return await refresh_rates(db)
        return dict(DEFAULT_RATES_TO_USD)

    newest = max(r.updated_at for r in rows)
    if fetch_if_stale and utcnow() - newest >= STALE_AFTER:
        return await refresh_rates(db)

    stored = {r.currency: float(r.rate_to_usd) for r in rows}
    return DEFAULT_RATES_TO_USD | stored | {"USD": 1.0}


def convert(amount: float, from_currency: str, to_currency: str, rates: dict[str, float]) -> float:
    src = from_currency.upper()
    dst = to_currency.upper()
    if src == dst:
        return amount
    src_rate = rates.get(src)
    dst_rate = rates.get(dst)
    if not src_rate or not dst_rate:
        return amount
    usd = amount * src_rate
    return round(usd / dst_rate, 2)
