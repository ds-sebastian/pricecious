import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app import checks
from app.ai import AIUsage, Extraction, ExtractionError
from app.database import utcnow
from app.extract_http import HttpCapture
from app.models import Item, NotificationLog, NotificationProfile, PriceHistory
from app.scraper import Capture, ScrapeError
from app.settings import AppSettings


def make_item(**fields) -> Item:
    defaults = {"id": 1, "url": "https://example.com", "name": "Widget", "current_price": 100.0, "in_stock": True}
    return Item(**defaults | fields)


def extraction(price=100.0, in_stock=True, price_confidence=0.9, in_stock_confidence=0.9) -> Extraction:
    return Extraction(
        price=price, in_stock=in_stock, price_confidence=price_confidence, in_stock_confidence=in_stock_confidence
    )


def test_accepted_price_updates_item_and_returns_history():
    item = make_item(consecutive_failures=3, last_error="old", error_type="scrape_failed")
    history = checks.apply_extraction(item, extraction(price=90.0, in_stock=False), AppSettings())

    assert (item.current_price, item.in_stock, item.consecutive_failures) == (90.0, False, 0)
    assert item.last_error is None and item.error_type is None
    assert item.last_checked is not None
    assert (history.price, history.in_stock, history.ai_model) == (90.0, False, "gemma3:4b")


def test_low_confidence_price_is_recorded_but_not_applied():
    item = make_item()
    history = checks.apply_extraction(item, extraction(price=80.0, price_confidence=0.3), AppSettings())

    assert item.current_price == 100.0
    assert item.error_type == "low_confidence"
    assert "30% confidence" in item.last_error
    assert history.price == 80.0


def test_large_change_with_middling_confidence_is_applied_but_flagged():
    item = make_item()
    checks.apply_extraction(item, extraction(price=150.0, price_confidence=0.6), AppSettings())

    assert item.current_price == 150.0
    assert item.error_type == "low_confidence"
    assert "please verify" in item.last_error


@pytest.mark.parametrize("price", [250.0, 20.0])
def test_outliers_are_rejected_in_both_directions(price):
    item = make_item()
    settings = AppSettings(price_outlier_threshold_enabled=True, price_outlier_threshold_percent=50)
    history = checks.apply_extraction(item, extraction(price=price, in_stock=False), settings)

    assert history is None
    assert item.current_price == 100.0
    assert item.in_stock is True
    assert item.error_type == "outlier_rejected"


def test_outlier_check_is_off_by_default():
    item = make_item()
    checks.apply_extraction(item, extraction(price=250.0), AppSettings())
    assert item.current_price == 250.0


@pytest.mark.parametrize("price", [0.001, 200_000.0])
def test_prices_outside_sanity_bounds_are_rejected(price):
    item = make_item()
    assert checks.apply_extraction(item, extraction(price=price), AppSettings()) is None
    assert item.error_type == "price_out_of_bounds"


def test_missing_price_warns():
    item = make_item()
    history = checks.apply_extraction(item, extraction(price=None, in_stock=True), AppSettings())

    assert history is None
    assert item.error_type == "no_price"


def test_sold_out_page_without_price_is_not_a_warning():
    item = make_item()
    checks.apply_extraction(item, extraction(price=None, in_stock=False), AppSettings())
    assert item.last_error is None


def test_low_confidence_stock_is_ignored():
    item = make_item()
    checks.apply_extraction(item, extraction(in_stock=False, in_stock_confidence=0.2), AppSettings())
    assert item.in_stock is True


async def test_claim_is_exclusive_until_stale(db):
    item = Item(url="https://example.com", name="Widget")
    db.add(item)
    await db.commit()

    assert await checks.claim(db, [item.id]) == [item.id]
    assert await checks.claim(db, [item.id]) == []

    item.refresh_started_at = utcnow() - checks.CLAIM_TIMEOUT - timedelta(minutes=1)
    await db.commit()
    assert await checks.claim(db, [item.id]) == [item.id]


async def test_claim_skips_paused_items_unless_asked(db):
    item = Item(url="https://example.com", name="Paused", is_active=False)
    db.add(item)
    await db.commit()

    assert await checks.claim(db) == []
    assert await checks.claim(db, [item.id], active_only=False) == [item.id]


async def test_claim_due_respects_item_profile_and_global_intervals(db):
    now = utcnow()
    profile = NotificationProfile(name="Hourly", apprise_url="json://localhost", check_interval_minutes=60)
    db.add(profile)
    await db.flush()
    never = Item(url="https://a.com", name="never checked")
    fresh = Item(url="https://b.com", name="fresh", last_checked=now - timedelta(minutes=10))
    own = Item(
        url="https://c.com", name="own interval", check_interval_minutes=5, last_checked=now - timedelta(minutes=6)
    )
    via_profile = Item(
        url="https://d.com",
        name="profile",
        notification_profile_id=profile.id,
        last_checked=now - timedelta(minutes=30),
    )
    stale = Item(url="https://e.com", name="stale", last_checked=now - timedelta(hours=3))
    db.add_all([never, fresh, own, via_profile, stale])
    await db.commit()

    due = await checks.claim_due(db, AppSettings(refresh_interval_minutes=120))

    assert sorted(due) == sorted([never.id, own.id, stale.id])


def test_interval_never_drops_below_minimum():
    assert checks.interval_minutes(make_item(check_interval_minutes=1), 60) == checks.MIN_INTERVAL_MINUTES
    assert checks.interval_minutes(make_item(), 90) == 90


async def test_startup_releases_leftover_claims(db):
    item = Item(url="https://example.com", name="Stuck", is_refreshing=True, refresh_started_at=utcnow())
    db.add(item)
    await db.commit()

    await checks.release_all_claims()

    await db.refresh(item)
    assert item.is_refreshing is False


async def test_cancelled_check_releases_its_claim(db, monkeypatch):
    item = Item(url="https://example.com", name="Cancelled")
    db.add(item)
    await db.commit()
    await checks.claim(db, [item.id])
    monkeypatch.setattr(checks, "_slots", asyncio.Semaphore(0))

    task = asyncio.create_task(checks.check_item(item.id))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    await db.refresh(item)
    assert item.is_refreshing is False


@pytest.fixture
async def claimed_item(db):
    profile = NotificationProfile(name="Alerts", apprise_url="json://localhost")
    db.add(profile)
    await db.flush()
    item = Item(
        url="https://example.com",
        name="Widget",
        current_price=120.0,
        target_price=100.0,
        notification_profile_id=profile.id,
    )
    db.add(item)
    await db.commit()
    await checks.claim(db, [item.id])
    return item


async def test_successful_check_saves_webp_thumb_history_and_notifies(db, claimed_item, png, monkeypatch):
    monkeypatch.setattr(checks.scraper, "capture", AsyncMock(return_value=Capture(png, "page text")))
    monkeypatch.setattr(
        checks.ai,
        "extract_detailed",
        AsyncMock(
            return_value=(
                extraction(price=95.0),
                AIUsage(prompt_tokens=200, completion_tokens=30, cost_usd=0.001),
            )
        ),
    )
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(checks.notify, "send", send)

    await checks.check_item(claimed_item.id)

    await db.refresh(claimed_item)
    assert claimed_item.current_price == 95.0
    assert claimed_item.is_refreshing is False
    assert claimed_item.last_extraction_method == "vision"
    assert (claimed_item.ai_input_tokens, claimed_item.ai_output_tokens) == (200, 30)
    assert claimed_item.screenshot_updated_at is not None
    assert checks.screenshot_file(claimed_item.id).is_file()
    assert checks.thumbnail_file(claimed_item.id).is_file()

    history = (await db.scalars(select(PriceHistory))).all()
    assert len(history) == 1
    assert history[0].price == 95.0
    assert history[0].screenshot_file is not None
    assert checks.history_screenshot_file(history[0].screenshot_file).is_file()

    titles = [call.args[1] for call in send.await_args_list]
    assert titles == ["Price drop: Widget", "Target price reached: Widget"]


async def test_tier0_http_fast_path_and_304_skip_browser(db, claimed_item, monkeypatch):
    claimed_item.extraction_mode = "http"
    await db.commit()

    capture_mock = AsyncMock()
    monkeypatch.setattr(checks.scraper, "capture", capture_mock)
    monkeypatch.setattr(checks.notify, "send", AsyncMock(return_value=True))
    monkeypatch.setattr(
        checks.extract_http,
        "fetch_structured",
        AsyncMock(
            side_effect=[
                HttpCapture(
                    etag='"e1"',
                    title="Widget Pro | Store",
                    text="Widget Pro $95.00",
                    extraction=extraction(price=95.0),
                    method="json_ld",
                ),
                HttpCapture(not_modified=True, etag='"e1"'),
            ]
        ),
    )

    await checks.check_item(claimed_item.id)
    await db.refresh(claimed_item)
    assert claimed_item.current_price == 95.0
    assert claimed_item.last_extraction_method == "json_ld"
    assert claimed_item.http_etag == '"e1"'
    assert claimed_item.ai_calls == 0

    await checks.claim(db, [claimed_item.id])
    await checks.check_item(claimed_item.id)
    await db.refresh(claimed_item)
    assert claimed_item.last_extraction_method == "http_304"
    assert claimed_item.ai_skips == 1
    capture_mock.assert_not_called()


async def test_dom_structured_shortcut_skips_ai_after_recent_vision(db, claimed_item, png, monkeypatch):
    claimed_item.ai_checked_at = utcnow()
    claimed_item.screenshot_updated_at = utcnow()
    await db.commit()

    monkeypatch.setattr(checks.extract_http, "fetch_structured", AsyncMock(return_value=None))
    monkeypatch.setattr(
        checks.scraper,
        "capture",
        AsyncMock(
            return_value=Capture(
                png,
                "Widget $88",
                structured=extraction(price=88.0),
                structured_method="json_ld",
            )
        ),
    )
    ai_mock = AsyncMock()
    monkeypatch.setattr(checks.ai, "extract_detailed", ai_mock)
    monkeypatch.setattr(checks.notify, "send", AsyncMock(return_value=True))

    await checks.check_item(claimed_item.id)
    await db.refresh(claimed_item)
    assert claimed_item.current_price == 88.0
    assert claimed_item.last_extraction_method == "dom_json_ld"
    ai_mock.assert_not_called()


async def test_page_text_is_only_sent_when_enabled(db, claimed_item, png, monkeypatch):
    monkeypatch.setattr(checks.extract_http, "fetch_structured", AsyncMock(return_value=None))
    monkeypatch.setattr(checks.scraper, "capture", AsyncMock(return_value=Capture(png, "x" * 10_000)))
    extract_mock = AsyncMock(return_value=(extraction(), AIUsage()))
    monkeypatch.setattr(checks.ai, "extract_detailed", extract_mock)
    monkeypatch.setattr(checks.notify, "send", AsyncMock())

    await checks.check_item(claimed_item.id)
    assert extract_mock.await_args.kwargs["page_text"] is None

    await checks.app_settings.save(db, {"text_context_enabled": True, "text_context_length": 1000})
    await checks.claim(db, [claimed_item.id])
    await checks.check_item(claimed_item.id, force_ai=True)
    assert extract_mock.await_args.kwargs["page_text"] == "x" * 1000


async def test_scrape_failure_keeps_what_the_browser_saw(db, claimed_item, png, monkeypatch):
    error = ScrapeError("Page looks blocked by a bot check ('captcha')", Capture(png, "captcha"))
    monkeypatch.setattr(checks.scraper, "capture", AsyncMock(side_effect=error))

    await checks.check_item(claimed_item.id)

    await db.refresh(claimed_item)
    assert claimed_item.error_type == "scrape_failed"
    assert "bot check" in claimed_item.last_error
    assert claimed_item.consecutive_failures == 1
    assert claimed_item.is_refreshing is False
    assert checks.screenshot_file(claimed_item.id).exists()


async def test_ai_failure_reports_the_reason(db, claimed_item, png, monkeypatch):
    monkeypatch.setattr(checks.scraper, "capture", AsyncMock(return_value=Capture(png, "")))
    monkeypatch.setattr(
        checks.ai,
        "extract_detailed",
        AsyncMock(side_effect=ExtractionError("Invalid API key\ndetails")),
    )

    await checks.check_item(claimed_item.id)

    await db.refresh(claimed_item)
    assert claimed_item.error_type == "ai_failed"
    assert claimed_item.last_error == "AI extraction failed: Invalid API key"


async def test_repeated_failures_pause_the_item_and_notify_on_error(db, claimed_item, monkeypatch):
    await db.execute(NotificationProfile.__table__.update().values(notify_on_error=True))
    await db.commit()
    monkeypatch.setattr(checks.scraper, "capture", AsyncMock(side_effect=ScrapeError("timeout")))
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(checks.notify, "send", send)
    await checks.app_settings.save(db, {"max_consecutive_failures": 2})

    await checks.check_item(claimed_item.id)
    await checks.claim(db, [claimed_item.id])
    await checks.check_item(claimed_item.id)

    await db.refresh(claimed_item)
    assert claimed_item.is_active is False
    assert claimed_item.error_type == "auto_deactivated"
    assert claimed_item.last_error.startswith("Paused after 2 failed checks")
    assert send.await_count == 1
    assert "Checks paused: Widget" in send.await_args.args[1]
    assert (await db.scalar(select(NotificationLog.event_type))) == "auto_paused"


async def test_scheduler_tick_claims_due_items(db, monkeypatch):
    item = Item(url="https://example.com", name="Due")
    db.add(item)
    await db.commit()
    enqueued = []
    monkeypatch.setattr(checks, "enqueue", lambda ids, jitter: enqueued.extend(ids))
    monkeypatch.setattr(checks, "HEARTBEAT_SECONDS", 0)
    monkeypatch.setattr(checks.forecast, "forecast_all", AsyncMock())
    monkeypatch.setattr(checks.fx, "refresh_rates", AsyncMock())

    task = asyncio.create_task(checks.run_scheduler())
    while not enqueued:
        await asyncio.sleep(0.01)
    task.cancel()

    assert enqueued == [item.id]


async def test_first_check_names_the_item_and_detects_currency(db, png, monkeypatch):
    item = Item(url="https://shop.example.co.uk/x")
    db.add(item)
    await db.commit()
    await checks.claim(db, [item.id])
    capture = Capture(png, "", "Acme Grinder | Shop")
    monkeypatch.setattr(checks.scraper, "capture", AsyncMock(return_value=capture))
    monkeypatch.setattr(checks.ai, "extract_detailed", AsyncMock(return_value=(extraction(price=10.0), AIUsage())))

    await checks.check_item(item.id)

    await db.refresh(item)
    assert item.name == "Acme Grinder"
    assert item.currency == "GBP"


def test_currency_is_detected_once_and_then_left_alone():
    item = make_item(currency=None)
    checks.apply_extraction(item, Extraction(price=10.0, price_confidence=0.9, currency="EUR"), AppSettings())
    assert item.currency == "EUR"
    checks.apply_extraction(item, Extraction(price=10.0, price_confidence=0.9, currency="USD"), AppSettings())
    assert item.currency == "EUR"


async def test_new_low_is_announced(db, claimed_item, png, monkeypatch):
    await db.execute(NotificationProfile.__table__.update().values(notify_on_new_low=True))
    now = utcnow()
    db.add_all(
        PriceHistory(item_id=claimed_item.id, timestamp=now - timedelta(days=d), price=p, price_confidence=0.9)
        for d, p in [(40, 130.0), (20, 110.0), (1, 120.0)]
    )
    await db.commit()
    monkeypatch.setattr(checks.scraper, "capture", AsyncMock(return_value=Capture(png, "")))
    monkeypatch.setattr(checks.ai, "extract_detailed", AsyncMock(return_value=(extraction(price=105.0), AIUsage())))
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(checks.notify, "send", send)

    await checks.check_item(claimed_item.id)

    assert [call.args[1] for call in send.await_args_list] == ["Lowest price yet: Widget"]


# Change detection

PAGE = "Acme Grinder $149.00 Add to cart Reviews: great grinder, 4.8 stars"


@pytest.fixture
async def tracked(db, png, monkeypatch):
    item = Item(url="https://example.com", name="Grinder", extraction_mode="browser")
    db.add(item)
    await db.commit()
    page = {"text": PAGE, "selector_text": ""}
    monkeypatch.setattr(
        checks.scraper,
        "capture",
        AsyncMock(side_effect=lambda *a, **k: Capture(png, page["text"], "", page["selector_text"])),
    )
    extract_mock = AsyncMock(return_value=(extraction(price=149.0), AIUsage()))
    monkeypatch.setattr(checks.ai, "extract_detailed", extract_mock)
    monkeypatch.setattr(checks.notify, "send", AsyncMock())

    async def check(**kwargs):
        await checks.claim(db, [item.id])
        await checks.check_item(item.id, **kwargs)
        await db.refresh(item)

    await check()
    assert extract_mock.await_count == 1
    return item, page, extract_mock, check


async def test_unchanged_page_skips_the_ai(db, tracked):
    item, page, extract, check = tracked
    page["text"] = PAGE.replace("great grinder, 4.8 stars", "love it, 4.9 stars")

    await check()

    assert extract.await_count == 1
    assert (item.ai_calls, item.ai_skips) == (1, 1)
    assert item.current_price == 149.0


@pytest.mark.parametrize(
    "change",
    [
        lambda page: page.update(text=PAGE.replace("$149.00", "$129.00")),
        lambda page: page.update(text=PAGE.replace("Add to cart", "Sold out")),
        lambda page: page.update(text="Acme Grinder Add to cart"),
    ],
)
async def test_relevant_changes_go_to_the_ai(tracked, change):
    _, page, extract, check = tracked
    change(page)
    await check()
    assert extract.await_count == 2


async def test_manual_checks_always_use_the_ai(tracked):
    _, _, extract, check = tracked
    await check(force_ai=True)
    assert extract.await_count == 2


async def test_ai_runs_at_least_daily_and_after_warnings(db, tracked):
    _, _, extract, check = tracked
    await db.execute(Item.__table__.update().values(ai_checked_at=utcnow() - checks.AI_RECHECK))
    await db.commit()
    await check()
    assert extract.await_count == 2

    await db.execute(Item.__table__.update().values(last_error="Large price change; please verify"))
    await db.commit()
    await check()
    assert extract.await_count == 3


async def test_skipping_can_be_turned_off(db, tracked):
    _, _, extract, check = tracked
    await checks.app_settings.save(db, {"skip_unchanged_pages": False})
    await check()
    assert extract.await_count == 2


async def test_selector_scopes_the_fingerprint(db, png, monkeypatch):
    item = Item(url="https://example.com", name="Grinder", selector=".price", extraction_mode="browser")
    db.add(item)
    await db.commit()
    texts = iter([PAGE + " Related: $19.99", PAGE + " Related: $24.99"])
    monkeypatch.setattr(
        checks.scraper, "capture", AsyncMock(side_effect=lambda *a, **k: Capture(png, next(texts), "", "$149.00"))
    )
    extract_mock = AsyncMock(return_value=(extraction(price=149.0), AIUsage()))
    monkeypatch.setattr(checks.ai, "extract_detailed", extract_mock)

    for _ in range(2):
        await checks.claim(db, [item.id])
        await checks.check_item(item.id)

    assert extract_mock.await_count == 1


async def test_editing_an_item_forces_a_fresh_ai_check(client, db, tracked):
    item, _, extract, check = tracked
    response = await client.put(
        f"/api/items/{item.id}",
        json={"url": item.url, "custom_prompt": "Use the 2 kg bag", "extraction_mode": "browser"},
    )
    assert response.status_code == 200
    await check()
    assert extract.await_count == 2


def test_ranges_and_sales_are_recorded():
    item = make_item(current_price=1899.0)
    sale = Extraction(
        price=1799.0, price_high=2048.0, regular_price=1899.0, promotion="Limited Time Offer", price_confidence=0.9
    )

    history = checks.apply_extraction(item, sale, AppSettings())

    assert (item.current_price, item.price_high, item.regular_price, item.promotion) == (
        1799.0,
        2048.0,
        1899.0,
        "Limited Time Offer",
    )
    assert (history.price_high, history.regular_price, history.promotion) == (2048.0, 1899.0, "Limited Time Offer")

    checks.apply_extraction(item, extraction(price=1899.0), AppSettings())
    assert (item.price_high, item.regular_price, item.promotion) == (None, None, None)


async def test_unexpected_crash_records_failure_and_prevents_tight_loop(db, claimed_item, png, monkeypatch):
    monkeypatch.setattr(checks.scraper, "capture", AsyncMock(return_value=Capture(png, "page text")))
    monkeypatch.setattr(
        checks,
        "_save_screenshot",
        AsyncMock(side_effect=PermissionError(13, "Permission denied", "screenshots/item_1.tmp")),
    )

    await checks.check_item(claimed_item.id)

    await db.refresh(claimed_item)
    assert claimed_item.is_refreshing is False
    assert claimed_item.error_type == "check_failed"
    assert "Permission denied" in (claimed_item.last_error or "")
    assert claimed_item.consecutive_failures == 1
    assert claimed_item.last_checked is not None
    assert await checks.claim_due(db, AppSettings(refresh_interval_minutes=60)) == []


async def test_check_passes_item_name_to_ai(db, claimed_item, png, monkeypatch):
    monkeypatch.setattr(checks.extract_http, "fetch_structured", AsyncMock(return_value=None))
    monkeypatch.setattr(checks.scraper, "capture", AsyncMock(return_value=Capture(png, "text", "Title | Store")))
    extract_mock = AsyncMock(return_value=(extraction(price=99.0), AIUsage()))
    monkeypatch.setattr(checks.ai, "extract_detailed", extract_mock)
    monkeypatch.setattr(checks.notify, "send", AsyncMock())

    await checks.check_item(claimed_item.id)
    assert extract_mock.await_args.kwargs["item_name"] == "Widget"

    claimed_item.name = None
    await db.commit()
    await checks.claim(db, [claimed_item.id])
    await checks.check_item(claimed_item.id, force_ai=True)
    assert extract_mock.await_args.kwargs["item_name"] == "Title"
