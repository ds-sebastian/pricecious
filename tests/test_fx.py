from unittest.mock import AsyncMock, MagicMock

import httpx

from app import fx


async def test_fx_refresh_persists_and_converts(db, monkeypatch):
    resp = MagicMock(spec=httpx.Response)
    resp.raise_for_status = MagicMock()
    resp.json.return_value = {"base": "USD", "rates": {"EUR": 0.8, "GBP": 0.5}}

    client = MagicMock(spec=httpx.AsyncClient)
    client.get = AsyncMock(return_value=resp)
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=client)
    cm.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(fx.httpx, "AsyncClient", lambda **k: cm)

    rates = await fx.refresh_rates(db)
    # 1 USD = 0.8 EUR -> 1 EUR = 1.25 USD; 1 USD = 0.5 GBP -> 1 GBP = 2.0 USD
    assert rates["EUR"] == 1.25
    assert rates["GBP"] == 2.0

    # 100 EUR -> 125 USD -> 62.5 GBP
    assert fx.convert(100.0, "EUR", "GBP", rates) == 62.5
    assert fx.convert(50.0, "USD", "USD", rates) == 50.0

    stored = await fx.get_rates(db, fetch_if_stale=False)
    assert stored["EUR"] == 1.25
