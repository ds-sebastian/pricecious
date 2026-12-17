import io
import json
import logging
from unittest.mock import AsyncMock, MagicMock
from urllib.parse import parse_qs, urlparse

import pytest
from PIL import Image

from app import scraper
from app.config import reset_env
from app.scraper import Capture, ScrapeError, browserless_url, content_problem
from app.urls import UnresolvableHostError, UnsafeURLError

BROWSERLESS_ENV = [
    "BROWSERLESS_URL",
    "BROWSERLESS_TOKEN",
    "BROWSERLESS_BLOCK_ADS",
    "BROWSERLESS_STEALTH",
    "BROWSERLESS_HEADLESS",
    "BROWSERLESS_VIEWPORT_WIDTH",
    "BROWSERLESS_VIEWPORT_HEIGHT",
]


@pytest.fixture
def env(monkeypatch):
    for name in BROWSERLESS_ENV:
        monkeypatch.delenv(name, raising=False)
    reset_env()

    def setenv(key: str, value: str) -> None:
        monkeypatch.setenv(key, value)
        reset_env()

    return setenv


def query(url):
    return {key: values[0] for key, values in parse_qs(urlparse(url).query).items()}


def test_browserless_url_without_options_is_unchanged(env):
    assert browserless_url("ws://browserless:3000") == "ws://browserless:3000"


def test_browserless_url_combines_options(env):
    env("BROWSERLESS_TOKEN", "secret")
    env("BROWSERLESS_BLOCK_ADS", "true")
    env("BROWSERLESS_STEALTH", "1")
    env("BROWSERLESS_HEADLESS", "new")
    env("BROWSERLESS_VIEWPORT_WIDTH", "1920")
    env("BROWSERLESS_VIEWPORT_HEIGHT", "1080")

    params = query(browserless_url("ws://host:3000/chromium?timeout=60000"))

    assert params["timeout"] == "60000"
    assert params["token"] == "secret"
    assert params["blockAds"] == "true"
    assert json.loads(params["launch"]) == {
        "stealth": True,
        "headless": "new",
        "defaultViewport": {"width": 1920, "height": 1080},
    }


def test_browserless_url_parses_headless_booleans_and_ignores_bad_viewport(env):
    env("BROWSERLESS_HEADLESS", "TRUE")
    env("BROWSERLESS_VIEWPORT_WIDTH", "wide")
    env("BROWSERLESS_BLOCK_ADS", "false")

    params = query(browserless_url("ws://host"))

    assert json.loads(params["launch"]) == {"headless": True}
    assert "blockAds" not in params


@pytest.mark.parametrize("path", ["/chromium", "/chrome", "/devtools/browser/abc"])
async def test_known_endpoints_skip_discovery(monkeypatch, path):
    client = MagicMock()
    monkeypatch.setattr(scraper.httpx, "AsyncClient", client)
    assert await scraper._resolve_ws_url(f"ws://host:3000{path}") == f"ws://host:3000{path}"
    client.assert_not_called()


async def test_plain_chrome_discovers_websocket_url(monkeypatch):
    response = MagicMock()
    response.json.return_value = {"webSocketDebuggerUrl": "ws://host:9222/devtools/browser/123"}
    http = AsyncMock()
    http.get.return_value = response
    client = MagicMock()
    client.return_value.__aenter__.return_value = http
    monkeypatch.setattr(scraper.httpx, "AsyncClient", client)

    assert await scraper._resolve_ws_url("ws://host:9222") == "ws://host:9222/devtools/browser/123"
    http.get.assert_awaited_once_with("http://host:9222/json/version")


async def test_discovery_failure_falls_back_to_base_url(monkeypatch):
    client = MagicMock()
    client.return_value.__aenter__.side_effect = ConnectionError
    monkeypatch.setattr(scraper.httpx, "AsyncClient", client)
    assert await scraper._resolve_ws_url("wss://host") == "wss://host"


async def test_connection_error_does_not_leak_the_token(env, monkeypatch):
    env("BROWSERLESS_TOKEN", "super-secret")
    env("BROWSERLESS_URL", "ws://browserless:3000/chromium")
    monkeypatch.setattr(
        scraper.CDPClient,
        "connect",
        AsyncMock(side_effect=Exception("401 Unauthorized token=super-secret")),
    )

    with pytest.raises(ScrapeError) as error:
        await scraper.start()

    assert "super-secret" not in str(error.value)
    assert "authentication was rejected" in str(error.value)
    assert scraper._conn.client is None


async def test_start_strips_headless_chrome_from_user_agent(env, monkeypatch):
    env("BROWSERLESS_URL", "ws://browserless:3000/chromium")
    fake_cdp = MagicMock()
    fake_cdp.is_connected = True
    fake_cdp.send = AsyncMock(return_value={"userAgent": "Mozilla/5.0 HeadlessChrome/136.0.0.0 Safari/537.36"})
    fake_cdp.close = AsyncMock()
    monkeypatch.setattr(scraper.CDPClient, "connect", AsyncMock(return_value=fake_cdp))
    scraper._conn.client = None

    await scraper.start()
    assert scraper._conn.user_agent == "Mozilla/5.0 Chrome/136.0.0.0 Safari/537.36"
    await scraper.stop()


def image_bytes(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_content_checks(png):
    assert content_problem(png, "Widget $19.99 Add to cart") is None
    assert content_problem(b"tiny", "") == "Page looks blank"
    blank = image_bytes(Image.new("RGB", (4000, 3000), "white"))
    assert content_problem(blank + b"\0" * 10_000, "") == "Page looks blank"
    assert "blocked" in content_problem(png, "Please complete the captcha to continue")
    restricted = "Sorry, due to website restrictions we are unable to display the requested page."
    assert content_problem(png, restricted) == "The site blocked the page ('unable to display the requested page')"
    assert content_problem(png, "captcha " + "word " * 200) is None


async def test_capture_rejects_unsafe_urls():
    with pytest.raises(ScrapeError, match="Blocked URL"):
        await scraper.capture("http://127.0.0.1:8000/admin")


async def test_capture_retries_once(monkeypatch, png):
    attempt = AsyncMock(side_effect=[ScrapeError("Page failed to load: timeout"), Capture(png, "ok")])
    monkeypatch.setattr(scraper, "_capture_once", attempt)
    monkeypatch.setattr(scraper, "RETRY_DELAY_SECONDS", 0)

    assert (await scraper.capture("https://example.com")).text == "ok"
    assert attempt.await_count == 2


async def test_capture_gives_up_after_last_attempt(monkeypatch):
    monkeypatch.setattr(scraper, "_capture_once", AsyncMock(side_effect=ScrapeError("still broken")))
    monkeypatch.setattr(scraper, "RETRY_DELAY_SECONDS", 0)
    with pytest.raises(ScrapeError, match="still broken"):
        await scraper.capture("https://example.com")


async def test_network_guard_quietly_skips_hosts_that_do_not_resolve(monkeypatch, caplog):
    validate = AsyncMock(side_effect=UnresolvableHostError("Hostname could not be resolved: t.example"))
    monkeypatch.setattr(scraper, "validate_url_async", validate)
    monkeypatch.setattr(scraper.asyncio, "sleep", AsyncMock())

    with caplog.at_level(logging.WARNING, logger="app.scraper"):
        allowed = await scraper._check_request_url("https://t.example/event?secret=1", set(), "XHR")

    assert allowed is False
    assert validate.await_count == 2
    assert caplog.records == []


async def test_network_guard_warns_once_per_private_origin(monkeypatch, caplog):
    validate = AsyncMock(side_effect=UnsafeURLError("Private/internal addresses are not allowed: nas.lan"))
    monkeypatch.setattr(scraper, "validate_url_async", validate)
    reported: set[str] = set()

    with caplog.at_level(logging.WARNING, logger="app.scraper"):
        for secret in ("one", "two"):
            assert await scraper._check_request_url(f"http://nas.lan/admin?secret={secret}", reported) is False

    assert [r.message for r in caplog.records] == [
        "Blocked browser request to http://nas.lan: Private/internal addresses are not allowed: nas.lan"
    ]


async def test_network_guard_blocks_trackers_fonts_media_and_allows_public():
    assert await scraper._check_request_url("https://cdn.example.com/font.woff2", set(), "Font") is False
    assert await scraper._check_request_url("https://cdn.example.com/vid.mp4", set(), "Media") is False
    assert await scraper._check_request_url("https://www.google-analytics.com/g/collect", set(), "XHR") is False
    assert await scraper._check_request_url("https://cdn.example.com/app.js", set(), "Script") is True


@pytest.mark.parametrize(
    ("title", "name"),
    [
        ("Acme K65 Keyboard | Acme Store", "Acme K65 Keyboard"),
        ("Amazon.com: SoundHall NC700 Wireless Headphones : Electronics", "SoundHall NC700 Wireless Headphones"),
        ('Lumen 27" 4K Monitor \u2013 Lumen Displays', 'Lumen 27" 4K Monitor'),
        ("  Plain   title ", "Plain title"),
        ("", None),
    ],
)
def test_product_name_from_page_title(title, name):
    assert scraper.product_name(title) == name


async def test_run_page_capture_passes_dom_microdata(png):
    import asyncio
    import base64

    client = MagicMock()

    async def fake_send(method, params=None, *, session_id=None, timeout=None):
        if method == "Page.navigate":
            return {}
        if method == "Page.captureScreenshot":
            return {"data": base64.b64encode(png).decode()}
        if method == "Runtime.evaluate":
            expr = (params or {}).get("expression", "")
            if "jsonLdScripts" in expr:
                return {
                    "result": {
                        "value": {
                            "text": "OXO Shower Caddy Sold Out",
                            "title": "OXO Good Grip Aluminum Pole Corner Shower Caddy",
                            "selectorText": "",
                            "jsonLdScripts": [],
                            "metaTags": {},
                            "microdata": {
                                "price": "$119.99",
                                "priceCurrency": "USD",
                                "availability": "http://schema.org/OutOfStock",
                            },
                        }
                    }
                }
            return {"result": {"value": {"acted": False}}}
        return {}

    client.send = AsyncMock(side_effect=fake_send)
    dom_loaded, quiet = asyncio.Event(), asyncio.Event()
    dom_loaded.set()
    quiet.set()

    cap = await scraper._run_page_capture(
        client,
        "sess-1",
        "https://home.woot.com/offers/oxo",
        selector=None,
        scroll_pixels=350,
        timeout_ms=5000,
        dom_loaded=dom_loaded,
        quiet_event=quiet,
    )

    assert "itemprop" in scraper.EXTRACT_PAGE_JS
    assert cap.structured is not None
    assert cap.structured_method == "microdata"
    assert cap.structured.price == 119.99
    assert cap.structured.currency == "USD"
    assert cap.structured.in_stock is False


def test_prepare_page_js_avoids_scrolling_to_footer_prices():
    js = scraper.PREPARE_PAGE_JS
    assert "if (!anchored && scrollPixels)" in js
    assert "sold out" in js
    assert "bestseller" in js and "footer" in js
    assert "maxScanY" in js
