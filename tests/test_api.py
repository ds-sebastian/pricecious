from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select, update

from app import checks, events
from app.config import reset_env
from app.database import utcnow
from app.models import FXRate, Item, NotificationLog, PriceHistory
from app.scraper import Capture

ITEM = {"url": "https://example.com/product", "name": "Widget", "target_price": 100}


@pytest.fixture
def enqueued(monkeypatch):
    ids = []
    monkeypatch.setattr(checks, "enqueue", lambda item_ids, **_: ids.extend(item_ids))
    return ids


async def create_item(client, **fields):
    response = await client.post("/api/items", json=ITEM | fields)
    assert response.status_code == 201, response.text
    return response.json()


# Items


async def test_create_and_list_items(client):
    created = await create_item(client, tags=" gpu,  ssd ,gpu, ", selector="  ")

    assert created["tags"] == "gpu, ssd"
    assert created["selector"] is None
    assert created["interval"] == 60
    assert created["next_check"] is None
    listed = (await client.get("/api/items")).json()
    assert [item["name"] for item in listed] == ["Widget"]
    assert (await client.get("/api/tags")).json() == [{"name": "gpu", "count": 1}, {"name": "ssd", "count": 1}]


async def test_next_check_is_utc(client, db):
    item = await create_item(client, check_interval_minutes=30)
    await db.execute(Item.__table__.update().values(last_checked=utcnow()))
    await db.commit()

    listed = (await client.get("/api/items")).json()[0]
    assert listed["id"] == item["id"]
    assert listed["last_checked"].endswith("Z") or listed["last_checked"].endswith("+00:00")
    assert listed["interval"] == 30


async def test_unnamed_item_gets_currency_from_its_domain(client):
    created = await create_item(client, url="https://shop.example.de/grinder", name="  ")
    assert created["name"] is None
    assert created["currency"] == "EUR"

    updated = await client.put(f"/api/items/{created['id']}", json=ITEM | {"currency": "chf"})
    assert updated.json()["currency"] == "CHF"


@pytest.mark.parametrize("currency", ["", "  ", None])
async def test_blank_currency_is_detected_from_the_domain(client, currency):
    created = await create_item(client, url="https://shop.example.de/grinder", currency=currency)
    assert created["currency"] == "EUR"

    updated = await client.put(f"/api/items/{created['id']}", json=ITEM | {"currency": currency})
    assert updated.status_code == 200, updated.text


async def test_items_report_deals(client, db):
    item = await create_item(client)
    now = utcnow()
    db.add_all(
        PriceHistory(item_id=item["id"], price=price, timestamp=now - timedelta(days=days))
        for days, price in [(30, 120.0), (10, 110.0), (0, 99.0)]
    )
    await db.execute(Item.__table__.update().values(current_price=99.0))
    await db.commit()

    assert (await client.get("/api/items")).json()[0]["deal"] == "lowest_seen"


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({"url": "http://192.168.1.10/admin"}, 422),
        ({"url": "file:///etc/passwd"}, 422),
        ({"currency": "dollars"}, 422),
        ({"target_price": -1}, 422),
        ({"check_interval_minutes": 1}, 422),
        ({"crop_box": "1.5,0,0.2,0.2"}, 422),
        ({"notification_profile_id": 999}, 404),
        ({"product_id": 999}, 404),
    ],
)
async def test_invalid_items_are_rejected(client, fields, status):
    assert (await client.post("/api/items", json=ITEM | fields)).status_code == status


async def test_resuming_a_paused_item_resets_failures(client, db):
    item = await create_item(client)
    await db.execute(
        Item.__table__.update().values(
            is_active=False, consecutive_failures=20, error_type="auto_deactivated", last_error="Paused"
        )
    )
    await db.commit()

    updated = (await client.put(f"/api/items/{item['id']}", json=ITEM | {"is_active": True})).json()

    assert updated["is_active"] is True
    assert updated["consecutive_failures"] == 0
    assert updated["last_error"] is None


async def test_manual_price_edit_records_history_and_survives_sync(client):
    item = await create_item(client, current_price=100.0)
    updated = await client.put(
        f"/api/items/{item['id']}", json=ITEM | {"current_price": 85.0, "crop_box": "0.1,0.2,0.5,0.4"}
    )
    assert updated.status_code == 200
    assert updated.json()["current_price"] == 85.0
    assert updated.json()["crop_box"] == "0.1000,0.2000,0.5000,0.4000"

    hist = (await client.get(f"/api/items/{item['id']}/history")).json()["items"]
    assert len(hist) == 1
    assert hist[0]["price"] == 85.0
    assert hist[0]["extraction_method"] == "manual"


async def test_delete_item_removes_history_and_screenshot(client, db):
    item = await create_item(client)
    db.add(PriceHistory(item_id=item["id"], price=10))
    await db.commit()
    screenshot = checks.screenshot_file(item["id"])
    screenshot.parent.mkdir(parents=True, exist_ok=True)
    screenshot.write_bytes(b"webp")

    assert (await client.delete(f"/api/items/{item['id']}")).status_code == 204

    assert (await client.get("/api/items")).json() == []
    assert (await db.scalars(select(PriceHistory))).all() == []
    assert not screenshot.exists()
    assert (await client.delete(f"/api/items/{item['id']}")).status_code == 404


async def test_check_is_queued_once(client, enqueued):
    item = await create_item(client)

    first = await client.post(f"/api/items/{item['id']}/check")
    second = await client.post(f"/api/items/{item['id']}/check")

    assert (first.json(), second.json()) == ({"queued": True}, {"queued": False})
    assert enqueued == [item["id"]]
    assert (await client.get("/api/items")).json()[0]["is_refreshing"] is True


async def test_check_all_skips_running_and_paused_items(client, enqueued):
    idle = await create_item(client, name="Idle")
    running = await create_item(client, name="Running")
    await create_item(client, name="Paused", is_active=False)
    await client.post(f"/api/items/{running['id']}/check")

    response = await client.post("/api/items/check-all")

    assert response.json() == {"queued": 1, "recently_checked": 0}
    assert enqueued == [running["id"], idle["id"]]


async def test_check_all_skips_recently_checked_items(client, db, enqueued):
    fresh = await create_item(client, name="Fresh")
    stale = await create_item(client, name="Stale")
    new = await create_item(client, name="New")
    now = utcnow()
    await db.execute(Item.__table__.update().where(Item.id == fresh["id"]).values(last_checked=now))
    await db.execute(
        Item.__table__.update().where(Item.id == stale["id"]).values(last_checked=now - timedelta(minutes=10))
    )
    await db.commit()

    first = (await client.post("/api/items/check-all")).json()
    assert first == {"queued": 2, "recently_checked": 1}
    assert sorted(enqueued) == sorted([stale["id"], new["id"]])

    assert (await client.post(f"/api/items/{fresh['id']}/check")).json() == {"queued": True}


# Bulk items, products, export/import, FX, AI telemetry, notifications


async def test_bulk_item_actions(client):
    a = await create_item(client, name="A", tags="gpu")
    b = await create_item(client, name="B")

    assert (await client.post("/api/items/bulk", json={"action": "pause", "ids": [a["id"], b["id"]]})).json() == {
        "count": 2
    }
    assert all(not i["is_active"] for i in (await client.get("/api/items")).json())

    await client.post("/api/items/bulk", json={"action": "resume", "ids": [a["id"]]})
    await client.post("/api/items/bulk", json={"action": "tag", "ids": [b["id"]], "tag": "deal"})
    items = {i["id"]: i for i in (await client.get("/api/items")).json()}
    assert items[a["id"]]["is_active"] is True
    assert items[b["id"]]["tags"] == "deal"

    await client.post("/api/items/bulk", json={"action": "untag", "ids": [b["id"]], "tag": "deal"})
    await client.post("/api/items/bulk", json={"action": "delete", "ids": [b["id"]]})
    assert [i["id"] for i in (await client.get("/api/items")).json()] == [a["id"]]


async def test_products_compute_best_price_across_currencies(client, db):
    db.add_all([FXRate(currency="USD", rate_to_usd=1.0), FXRate(currency="EUR", rate_to_usd=1.2)])
    await db.commit()

    prod = (
        await client.post("/api/products", json={"name": "RTX 5080", "target_price": 1000, "currency": "USD"})
    ).json()
    us_item = await create_item(
        client, url="https://us.example/gpu", currency="USD", current_price=1100.0, product_id=prod["id"]
    )
    eu_item = await create_item(
        client, url="https://eu.example/gpu", currency="EUR", current_price=800.0, product_id=prod["id"], in_stock=True
    )

    listed = (await client.get("/api/products")).json()
    assert len(listed) == 1
    assert listed[0]["best_item_id"] == eu_item["id"]  # 800 EUR * 1.2 = 960 USD < 1100 USD
    assert listed[0]["best_price"] == 960.0
    assert listed[0]["best_store"] == "eu.example"
    assert listed[0]["in_stock_any"] is True
    assert sorted(listed[0]["item_ids"]) == sorted([us_item["id"], eu_item["id"]])

    assert (await client.delete(f"/api/products/{prod['id']}")).status_code == 204
    assert (await client.get("/api/items")).json()[0]["product_id"] is None


async def test_export_and_import_json_and_csv(client, db):
    it = await create_item(client, name="Exported", tags="desk")
    db.add(PriceHistory(item_id=it["id"], price=59.99, extraction_method="json_ld"))
    await db.commit()

    exported_json = (await client.get("/api/export?format=json")).json()
    assert len(exported_json["items"]) == 1
    assert exported_json["items"][0]["history"][0]["price"] == 59.99

    exported_csv = (await client.get("/api/export?format=csv")).text
    assert "https://example.com/product" in exported_csv

    # Import skips existing URL, creates valid new URL, rejects private URL
    imported = (
        await client.post(
            "/api/import",
            json={
                "items": [
                    {"url": it["url"], "name": "Dup"},
                    {
                        "url": "https://newshop.example/item",
                        "name": "New",
                        "history": [{"price": 45.0, "in_stock": True}],
                    },
                    {"url": "http://127.0.0.1/bad", "name": "Unsafe"},
                ]
            },
        )
    ).json()
    assert imported["created"] == 1
    assert imported["skipped"] == 1
    assert len(imported["errors"]) == 1


async def test_fx_ai_stats_and_notifications_endpoints(client, db):
    it = await create_item(client, name="Tracked")
    await db.execute(
        Item.__table__.update()
        .where(Item.id == it["id"])
        .values(ai_calls=3, ai_skips=7, ai_input_tokens=1500, ai_output_tokens=200, ai_cost_usd=0.012)
    )
    db.add(
        PriceHistory(
            item_id=it["id"],
            price=50.0,
            ai_provider="openai",
            ai_model="gpt-5-mini",
            input_tokens=500,
            output_tokens=80,
            cost_usd=0.004,
            extraction_method="vision",
        )
    )
    db.add(PriceHistory(item_id=it["id"], price=50.0, extraction_method="json_ld"))
    db.add(NotificationLog(item_id=it["id"], event_type="price_drop", title="Drop", body="Body", status="sent"))
    await db.commit()

    fx_res = (await client.get("/api/fx-rates")).json()
    assert fx_res["base"] == "USD" and "EUR" in fx_res["rates"]

    stats = (await client.get("/api/stats/ai")).json()
    assert stats["total_calls"] == 3
    assert stats["total_skips"] == 7
    assert stats["http_fast_path"] == 1
    assert stats["by_model"][0]["model"] == "gpt-5-mini"

    logs = (await client.get("/api/notifications")).json()
    assert len(logs) == 1 and logs[0]["title"] == "Drop"


# History


async def test_history_is_paginated_newest_first(client, db):
    item = await create_item(client)
    now = utcnow()
    db.add_all(PriceHistory(item_id=item["id"], price=p, timestamp=now - timedelta(days=p)) for p in range(1, 6))
    await db.commit()

    page = (await client.get(f"/api/items/{item['id']}/history?page=2&size=2")).json()

    assert page["total"] == 5
    assert [record["price"] for record in page["items"]] == [3, 4]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("", [10, 20, 30, 40]),
        ("min_price=15&max_price=35", [20, 30]),
        ("stock=in", [10]),
        ("stock=out", [20]),
        ("stock=unknown", [30, 40]),
        ("min_confidence=0.8", [10, 30]),
        ("confidence_below=0.5", [20]),
    ],
)
async def test_history_filters(client, db, query, expected):
    item = await create_item(client)
    now = utcnow()
    readings = [(10, True, 0.9), (20, False, 0.3), (30, None, 0.8), (40, None, None)]
    db.add_all(
        PriceHistory(item_id=item["id"], price=p, in_stock=s, price_confidence=c, timestamp=now - timedelta(hours=p))
        for p, s, c in readings
    )
    await db.commit()

    page = (await client.get(f"/api/items/{item['id']}/history?{query}")).json()

    assert sorted(record["price"] for record in page["items"]) == expected
    assert page["total"] == len(expected)


async def test_invalid_history_filters_are_rejected(client):
    item = await create_item(client)
    for query in ("stock=maybe", "min_confidence=2", "min_price=-1", "sort=asc"):
        assert (await client.get(f"/api/items/{item['id']}/history?{query}")).status_code == 422


async def test_editing_or_deleting_history_updates_current_price(client, db):
    item = await create_item(client)
    now = utcnow()
    older = PriceHistory(item_id=item["id"], price=50, in_stock=True, timestamp=now - timedelta(hours=2))
    latest = PriceHistory(item_id=item["id"], price=5000, in_stock=True, timestamp=now, promotion="Flash sale")
    db.add_all([older, latest])
    await db.commit()

    await client.put(f"/api/history/{latest.id}", json={"price": 55, "in_stock": False})
    current = (await client.get("/api/items")).json()[0]
    assert (current["current_price"], current["in_stock"], current["promotion"]) == (55, False, "Flash sale")
    edited = (await client.get(f"/api/items/{item['id']}/history")).json()["items"][0]
    assert edited["price_confidence"] is None

    await client.delete(f"/api/history/{latest.id}")
    current = (await client.get("/api/items")).json()[0]
    assert (current["current_price"], current["promotion"]) == (50, None)

    await client.delete(f"/api/history/{older.id}")
    assert (await client.get("/api/items")).json()[0]["current_price"] is None


async def _add_readings(db, item_id, readings):
    now = utcnow()
    db.add_all(
        PriceHistory(item_id=item_id, price=p, in_stock=s, price_confidence=c, timestamp=now - timedelta(hours=p))
        for p, s, c in readings
    )
    await db.commit()


async def _prices(client, item_id):
    return sorted(r["price"] for r in (await client.get(f"/api/items/{item_id}/history")).json()["items"])


async def test_bulk_delete_by_filters_only_touches_matching_readings(client, db):
    item, other = await create_item(client), await create_item(client, url="https://other.example/p")
    await _add_readings(db, item["id"], [(10, True, 0.9), (20, True, 0.2), (30, True, 0.3), (9999, True, 0.95)])
    await _add_readings(db, other["id"], [(20, True, 0.2)])

    low = {"action": "delete", "filters": {"confidence_below": 0.5}}
    assert (await client.post(f"/api/items/{item['id']}/history/bulk", json=low)).json() == {"count": 2}
    outrageous = {"action": "delete", "filters": {"min_price": 1000}}
    assert (await client.post(f"/api/items/{item['id']}/history/bulk", json=outrageous)).json() == {"count": 1}

    assert await _prices(client, item["id"]) == [10]
    assert await _prices(client, other["id"]) == [20]
    current = {i["id"]: i["current_price"] for i in (await client.get("/api/items")).json()}
    assert current == {item["id"]: 10, other["id"]: None}


async def test_bulk_delete_by_ids_ignores_other_items(client, db):
    item, other = await create_item(client), await create_item(client, url="https://other.example/p")
    await _add_readings(db, item["id"], [(10, True, 0.9), (20, True, 0.9)])
    await _add_readings(db, other["id"], [(30, True, 0.9)])
    ids = [r["id"] for r in (await client.get(f"/api/items/{item['id']}/history")).json()["items"]]
    other_ids = [r["id"] for r in (await client.get(f"/api/items/{other['id']}/history")).json()["items"]]

    body = {"action": "delete", "ids": [ids[0], *other_ids]}
    assert (await client.post(f"/api/items/{item['id']}/history/bulk", json=body)).json() == {"count": 1}
    assert await _prices(client, other["id"]) == [30]


async def test_bulk_update_backfills_a_confirmed_price(client, db):
    item = await create_item(client)
    await _add_readings(db, item["id"], [(10, True, 0.9), (12, None, 0.2), (13, True, 0.3)])
    await db.execute(update(PriceHistory).values(price_high=15, regular_price=11.5))
    await db.commit()

    body = {"action": "update", "filters": {"confidence_below": 0.5}, "price": 11}
    assert (await client.post(f"/api/items/{item['id']}/history/bulk", json=body)).json() == {"count": 2}

    readings = (await client.get(f"/api/items/{item['id']}/history")).json()["items"]
    fixed = [r for r in readings if r["price"] == 11]
    assert len(fixed) == 2
    assert all(r["price_confidence"] is None and r["price_high"] == 15 and r["regular_price"] == 11.5 for r in fixed)
    assert {r["in_stock"] for r in fixed} == {None, True}

    body = {"action": "update", "ids": [fixed[0]["id"]], "price": 12, "in_stock": False}
    await client.post(f"/api/items/{item['id']}/history/bulk", json=body)
    record = next(r for r in (await client.get(f"/api/items/{item['id']}/history")).json()["items"] if r["price"] == 12)
    assert (record["regular_price"], record["in_stock"], record["in_stock_confidence"]) == (None, False, None)


async def test_bulk_select_all_can_leave_readings_out(client, db):
    item = await create_item(client)
    await _add_readings(db, item["id"], [(10, True, 0.2), (20, True, 0.2), (30, True, 0.2)])
    readings = (await client.get(f"/api/items/{item['id']}/history")).json()["items"]
    keep = next(r["id"] for r in readings if r["price"] == 20)

    body = {"action": "delete", "filters": {"confidence_below": 0.5}, "exclude_ids": [keep]}
    assert (await client.post(f"/api/items/{item['id']}/history/bulk", json=body)).json() == {"count": 2}
    assert await _prices(client, item["id"]) == [20]


async def test_stock_can_be_set_back_to_unknown(client, db):
    item = await create_item(client)
    await _add_readings(db, item["id"], [(10, True, 0.9), (12, False, 0.9)])
    readings = (await client.get(f"/api/items/{item['id']}/history")).json()["items"]

    await client.put(f"/api/history/{readings[0]['id']}", json={"in_stock": None})
    body = {"action": "update", "ids": [readings[1]["id"]], "in_stock": None}
    assert (await client.post(f"/api/items/{item['id']}/history/bulk", json=body)).json() == {"count": 1}

    readings = (await client.get(f"/api/items/{item['id']}/history")).json()["items"]
    assert [(r["price"], r["in_stock"]) for r in readings] == [(10, None), (12, None)]
    await client.put(f"/api/history/{readings[0]['id']}", json={"price": 11})
    assert (await client.get(f"/api/items/{item['id']}/history")).json()["items"][0]["in_stock"] is None


async def test_item_takes_confidences_from_its_latest_reading(client, db):
    item = await create_item(client)
    await _add_readings(db, item["id"], [(10, True, 0.3)])
    await db.execute(update(PriceHistory).values(in_stock_confidence=0.4))
    await db.commit()
    latest = (await client.get(f"/api/items/{item['id']}/history")).json()["items"][0]

    await client.put(f"/api/history/{latest['id']}", json={"price": 10})
    current = (await client.get("/api/items")).json()[0]
    assert (current["current_price"], current["current_price_confidence"], current["in_stock_confidence"]) == (
        10,
        None,
        0.4,
    )


@pytest.mark.parametrize(
    "body",
    [
        {"action": "delete"},
        {"action": "delete", "ids": [1], "filters": {}},
        {"action": "delete", "ids": []},
        {"action": "update", "ids": [1]},
        {"action": "delete", "ids": [1], "exclude_ids": [2]},
        {"action": "update", "ids": [1], "price": -1},
        {"action": "delete", "filters": {"sort": "asc"}},
        {"action": "purge", "ids": [1]},
    ],
)
async def test_invalid_bulk_requests_are_rejected(client, body):
    item = await create_item(client)
    assert (await client.post(f"/api/items/{item['id']}/history/bulk", json=body)).status_code == 422


async def test_bulk_on_missing_item_is_404(client):
    response = await client.post("/api/items/999/history/bulk", json={"action": "delete", "filters": {}})
    assert response.status_code == 404


async def test_analytics_endpoint(client, db):
    item = await create_item(client)
    db.add_all(PriceHistory(item_id=item["id"], price=p, timestamp=utcnow() - timedelta(hours=p)) for p in (1, 2))
    await db.commit()

    data = (await client.get(f"/api/items/{item['id']}/analytics?days=7&std_dev_threshold=2")).json()

    assert data["stats"]["min"] == 1
    assert len(data["history"]) == 2
    assert (await client.get("/api/items/999/analytics")).status_code == 404


# Settings


async def test_settings_have_defaults_and_validate(client):
    settings = (await client.get("/api/settings")).json()
    assert settings["ai_model"] == "gemma3:4b"
    assert settings["smart_scroll_enabled"] is False

    saved = (await client.put("/api/settings", json={"ai_temperature": 0.4, "smart_scroll_enabled": True})).json()
    assert (saved["ai_temperature"], saved["smart_scroll_enabled"]) == (0.4, True)

    assert (await client.put("/api/settings", json={"ai_temperature": 5})).status_code == 422
    assert (await client.put("/api/settings", json={"unknown": 1})).status_code == 422
    assert (await client.put("/api/settings", json={"refresh_interval_minutes": 0})).status_code == 422


async def test_api_key_is_never_returned(client):
    saved = (await client.put("/api/settings", json={"ai_api_key": "sk-secret"})).json()
    assert saved["ai_api_key"] == "********"

    await client.put("/api/settings", json={"ai_api_key": "********", "ai_model": "gpt-5-mini"})
    assert (await client.get("/api/settings")).json()["ai_api_key"] == "********"

    await client.put("/api/settings", json={"ai_api_key": ""})
    assert (await client.get("/api/settings")).json()["ai_api_key"] == ""


async def test_forecast_refresh_starts_once(client, monkeypatch):
    spawned = []
    monkeypatch.setattr(checks, "spawn", lambda coro: spawned.append(coro.close()))
    monkeypatch.setattr("app.forecast.is_running", lambda: False)
    assert (await client.post("/api/forecasts/refresh")).json() == {"started": True}
    monkeypatch.setattr("app.forecast.is_running", lambda: True)
    assert (await client.post("/api/forecasts/refresh")).json() == {"started": False}
    assert len(spawned) == 1


# Notification profiles

PROFILE = {"name": "Discord", "apprise_url": "discord://webhook_id/webhook_token"}


async def test_profile_url_is_masked_and_kept_when_unchanged(client, monkeypatch):
    created = (await client.post("/api/notification-profiles", json=PROFILE)).json()
    assert created["apprise_url"] == "discord://********"

    renamed = PROFILE | {"name": "Renamed", "apprise_url": created["apprise_url"]}
    assert (await client.put(f"/api/notification-profiles/{created['id']}", json=renamed)).status_code == 200

    send = AsyncMock(return_value=True)
    monkeypatch.setattr("app.notify.send", send)
    assert (await client.post(f"/api/notification-profiles/{created['id']}/test")).status_code == 204
    assert send.await_args.args[0] == PROFILE["apprise_url"]


async def test_default_profile_auto_assigned_on_create(client):
    profile = (await client.post("/api/notification-profiles", json=PROFILE | {"is_default": True})).json()
    item = await create_item(client, name="AutoProfile")
    assert item["notification_profile_id"] == profile["id"]


async def test_profile_validation(client):
    await client.post("/api/notification-profiles", json=PROFILE)
    duplicate = await client.post("/api/notification-profiles", json=PROFILE)
    invalid = await client.post("/api/notification-profiles", json=PROFILE | {"name": "x", "apprise_url": "nope"})
    assert (duplicate.status_code, invalid.status_code) == (409, 422)


async def test_deleting_profile_unlinks_items(client):
    profile = (await client.post("/api/notification-profiles", json=PROFILE)).json()
    await create_item(client, notification_profile_id=profile["id"])

    assert (await client.delete(f"/api/notification-profiles/{profile['id']}")).status_code == 204
    assert (await client.get("/api/items")).json()[0]["notification_profile_id"] is None


async def test_failed_test_notification_is_reported(client, monkeypatch):
    monkeypatch.setattr("app.notify.send", AsyncMock(return_value=False))
    response = await client.post("/api/notification-profiles/test", json={"apprise_url": "json://example.com"})
    assert response.status_code == 502


# App shell, security, metrics, RSS & cache headers


async def test_health_metrics_feed_and_unknown_api_paths(client, db):
    assert (await client.get("/health")).json() == {"status": "ok"}
    assert (await client.get("/api/nope")).status_code == 404

    prom = await client.get("/metrics")
    assert prom.status_code == 200
    assert "pricecious_items_total" in prom.text

    feed = await client.get("/feed.xml")
    assert feed.status_code == 200
    assert "<feed xmlns=" in feed.text


async def test_optional_auth_cookie_api_key_and_trusted_header(client, monkeypatch):
    monkeypatch.setenv("PRICECIOUS_AUTH_PASSWORD", "secret123")
    monkeypatch.setenv("PRICECIOUS_API_KEY", "api-tok")
    monkeypatch.setenv("PRICECIOUS_TRUSTED_AUTH_HEADER", "X-Auth-User")
    reset_env()

    assert (await client.get("/api/items")).status_code == 401
    assert (await client.get("/screenshots/item_1.webp")).status_code == 401
    status = (await client.get("/api/auth/status")).json()
    assert status == {"enabled": True, "authenticated": False, "password_login": True, "user": None}

    assert (await client.post("/api/auth/login", json={"password": "wrong"})).status_code == 401
    login = await client.post("/api/auth/login", json={"password": "secret123"})
    assert login.status_code == 200 and login.json()["authenticated"] is True
    assert (await client.get("/api/items")).status_code == 200

    await client.post("/api/auth/logout")
    assert (await client.get("/api/items")).status_code == 401

    assert (await client.get("/api/items", headers={"Authorization": "Bearer api-tok"})).status_code == 200
    assert (await client.get("/api/items", headers={"X-Auth-User": "alice"})).status_code == 200


async def test_screenshot_cache_headers_and_sse_bus(client, db, png):
    item = await create_item(client)
    path = checks.screenshot_file(item["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)

    resp_v = await client.get(f"/screenshots/{path.name}?v=123")
    assert resp_v.status_code == 200
    assert "immutable" in resp_v.headers["cache-control"]

    # Verify EventBus publishes to active subscribers cleanly.
    async with events.bus.subscription() as queue:
        events.bus.publish("item.updated", {"id": item["id"]})
        evt, payload = await queue.get()
        assert (evt, payload) == ("item.updated", {"id": item["id"]})


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": "http://test", "Sec-Fetch-Site": "same-origin"},
        {"Origin": "https://trusted.example", "Sec-Fetch-Site": "cross-site"},
        {"Host": "prices.lan", "Origin": "https://prices.lan", "X-Forwarded-Proto": "https"},
    ],
)
async def test_same_origin_and_trusted_writes_are_allowed(client, headers):
    response = await client.put("/api/settings", json={"ai_model": "x"}, headers=headers)
    assert response.status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Sec-Fetch-Site": "cross-site"},
    ],
)
async def test_cross_origin_writes_are_rejected(client, headers):
    assert (await client.post("/api/items/check-all", headers=headers)).status_code == 403


async def test_edits_and_deletes_can_travel_as_post(client):
    item = await create_item(client)

    response = await client.post(f"/api/items/{item['id']}?_method=PUT", json={"url": item["url"], "name": "Renamed"})
    assert response.status_code == 200 and response.json()["name"] == "Renamed"
    assert (await client.post("/api/settings?_method=put", json={"ai_model": "llava"})).json()["ai_model"] == "llava"
    assert (await client.post(f"/api/items/{item['id']}?_method=DELETE")).status_code == 204
    assert (await client.get("/api/items")).json() == []


async def test_method_override_is_limited(client):
    item = await create_item(client)
    await client.get(f"/api/items/{item['id']}?_method=DELETE")
    assert (await client.post("/api/items/check-all?_method=GET")).status_code == 200
    cross_site = await client.post(
        f"/api/items/{item['id']}?_method=DELETE", headers={"Origin": "https://evil.example"}
    )
    assert cross_site.status_code == 403
    assert len((await client.get("/api/items")).json()) == 1


async def test_trusted_origin_gets_cors_headers(client):
    response = await client.get("/api/settings", headers={"Origin": "https://trusted.example"})
    assert response.headers["access-control-allow-origin"] == "https://trusted.example"


# AI settings test


@pytest.fixture
async def item_with_screenshot(client, db, png):
    item = await create_item(client)
    path = checks.screenshot_file(item["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)
    await db.execute(update(Item).where(Item.id == item["id"]).values(screenshot_updated_at=utcnow()))
    await db.commit()
    return item


async def test_ai_test_uses_unsaved_settings_and_saved_screenshot(client, item_with_screenshot, png, monkeypatch):
    ask = AsyncMock(return_value='{"price": 12.5, "currency": "usd", "price_confidence": 0.9}')
    monkeypatch.setattr("app.ai.ask", ask)

    response = await client.post(
        "/api/settings/test-ai", json={"item_id": item_with_screenshot["id"], "settings": {"ai_model": "llava"}}
    )

    result = response.json()
    assert result["extraction"]["price"] == 12.5
    assert result["extraction"]["currency"] == "USD"
    assert result["error"] is None
    screenshot, settings = ask.await_args.args
    assert screenshot == png
    assert settings.ai_model == "llava"
    assert (await client.get("/api/settings")).json()["ai_model"] == "gemma3:4b"


async def test_ai_test_reports_unparseable_replies_and_failures(client, item_with_screenshot, monkeypatch):
    monkeypatch.setattr("app.ai.ask", AsyncMock(return_value="I think it costs about twelve dollars"))
    result = (await client.post("/api/settings/test-ai", json={"item_id": item_with_screenshot["id"]})).json()
    assert result["extraction"] is None
    assert result["reply"] == "I think it costs about twelve dollars"
    assert "did not return JSON" in result["error"]

    monkeypatch.setattr("app.ai.ask", AsyncMock(side_effect=RuntimeError("model 'llava' not found")))
    failed = await client.post("/api/settings/test-ai", json={"item_id": item_with_screenshot["id"]})
    assert failed.status_code == 502
    assert failed.json()["detail"] == "The model call failed: model 'llava' not found"


async def test_ai_test_validates_settings(client, item_with_screenshot):
    response = await client.post(
        "/api/settings/test-ai", json={"item_id": item_with_screenshot["id"], "settings": {"ai_temperature": 9}}
    )
    assert response.status_code == 422


async def test_ai_test_captures_the_page_when_page_text_is_wanted(client, item_with_screenshot, png, monkeypatch):
    capture = AsyncMock(return_value=Capture(png, "Price: $12.50 " * 10))
    monkeypatch.setattr("app.scraper.capture", capture)
    ask = AsyncMock(return_value='{"price": 12.5}')
    monkeypatch.setattr("app.ai.ask", ask)

    await client.post(
        "/api/settings/test-ai",
        json={
            "item_id": item_with_screenshot["id"],
            "settings": {"text_context_enabled": True, "text_context_length": 20},
        },
    )

    capture.assert_awaited_once()
    assert ask.await_args.kwargs["page_text"] == "Price: $12.50 Price:"
