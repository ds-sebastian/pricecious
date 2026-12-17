"""Page capture through a shared Browserless/Chrome CDP connection."""

import asyncio
import base64
import io
import json
import logging
import re
from contextlib import suppress
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlparse, urlunparse

import httpx
from PIL import Image, ImageStat

from app import ai, extract_http
from app.cdp import CDPClient, CDPError
from app.config import get_env
from app.urls import UnresolvableHostError, UnsafeURLError, redact, validate_url_async

logger = logging.getLogger(__name__)

STEALTH_INIT_JS = """(() => {
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
    const OrigWS = window.WebSocket;
    window.WebSocket = function(url, protocols) {
        try {
            const h = new URL(url, location.href).hostname.toLowerCase().replace(/^\\[|\\]$/g, "");
            if (
                h === "localhost" || h === "0.0.0.0" || h === "::1" || h.endsWith(".local") ||
                /^127\\.|^10\\.|^192\\.168\\.|^169\\.254\\.|^172\\.(1[6-9]|2\\d|3[01])\\./.test(h) ||
                /^fe80:|^f[cd]/i.test(h)
            ) {
                throw new DOMException("Blocked unsafe WebSocket destination", "SecurityError");
            }
        } catch (e) {
            if (e instanceof DOMException) throw e;
        }
        return protocols === undefined ? new OrigWS(url) : new OrigWS(url, protocols);
    };
    window.WebSocket.prototype = OrigWS.prototype;
})();"""

PREPARE_PAGE_JS = """({ selector, scrollPixels }) => {
    let acted = false;
    const clickEl = (el) => {
        if (!el) return false;
        const r = el.getBoundingClientRect();
        const st = getComputedStyle(el);
        if (!r.width || !r.height || st.display === "none" || st.visibility === "hidden") return false;
        el.click();
        return true;
    };

    const cookieSel = "#onetrust-accept-btn-handler,#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll,"
        + ".cc-accept,[data-testid*='cookie-accept'],button[id*='cookie' i][class*='accept' i],"
        + "button[id*='consent' i],button[class*='cookie' i][class*='accept' i]";
    for (const el of document.querySelectorAll(cookieSel)) {
        if (clickEl(el)) { acted = true; break; }
    }
    if (!acted) {
        const acceptRe = /^(accept all|accept cookies|i agree|agree|allow all)$/i;
        for (const btn of document.querySelectorAll("button, [role=button]")) {
            if (acceptRe.test((btn.innerText || btn.textContent || "").trim()) && clickEl(btn)) { acted = true; break; }
        }
    }

    const dismissRe = new RegExp(
        "^\\\\s*(?:close\\\\b.*|dismiss\\\\b.*|[x\\\\u00d7\\\\u2715]|no,? thank(?:s| you)\\\\b.*"
        + "|not now|maybe later|continue (?:shopping|to (?:the )?site)|skip)\\\\s*$",
        "i"
    );
    let dismissed = 0;
    const modalSel = "[role=dialog],[aria-modal=true],[class*=modal i],[class*=popup i],[id*=modal i],[id*=popup i]";
    for (const modal of document.querySelectorAll(modalSel)) {
        if (dismissed >= 3) break;
        for (const ctrl of modal.querySelectorAll("button, a, [role=button]")) {
            const href = ctrl.tagName === "A" ? (ctrl.getAttribute("href") || "") : "";
            if (href && !href.startsWith("#") && !href.startsWith("javascript:")) continue;
            const label = (ctrl.innerText || ctrl.getAttribute("aria-label") || "").trim();
            if (dismissRe.test(label) && clickEl(ctrl)) { acted = true; if (++dismissed >= 3) break; }
        }
    }

    const viewport = innerWidth * innerHeight || 1;
    const pageText = (document.body && document.body.innerText.length) || 1;
    let hidden = 0;
    for (const el of document.querySelectorAll("body *")) {
        const st = getComputedStyle(el);
        if (st.position !== "fixed" || !(parseInt(st.zIndex) >= 10)) continue;
        const r = el.getBoundingClientRect();
        const w = Math.min(r.right, innerWidth) - Math.max(r.left, 0);
        const h = Math.min(r.bottom, innerHeight) - Math.max(r.top, 0);
        if (w <= 0 || h <= 0 || (w * h) / viewport < 0.25 || (el.innerText || "").length / pageText > 0.3) continue;
        el.style.setProperty("display", "none", "important");
        hidden++;
    }
    if (hidden) {
        acted = true;
        for (const el of [document.documentElement, document.body]) {
            if (el) el.style.setProperty("overflow", "auto", "important");
        }
    }

    let scrolled = false;
    let anchored = false;
    if (selector) {
        try {
            const target = document.querySelector(selector);
            if (target) {
                target.scrollIntoView({ block: "center", inline: "nearest" });
                scrolled = true;
                anchored = true;
            }
        } catch {}
    }
    if (!anchored) {
        const nonProductSel = "footer, aside, nav, header, [class*=recommend i], [class*=related i],"
            + " [class*=bestseller i], [class*=best-seller i], [class*=carousel i], [class*=similar i],"
            + " [class*=sponsored i], [class*=also-bought i], [class*=cross-sell i], [class*=upsell i],"
            + " [id*=recommend i], [id*=related i], [id*=bestseller i], [id*=best-seller i], [id*=footer i]";
        const isNonProduct = (el) => {
            try { return !!el.closest(nonProductSel); } catch { return false; }
        };
        const isVisible = (el) => {
            const r = el.getBoundingClientRect();
            const st = getComputedStyle(el);
            return r.width > 0 && r.height > 0 && st.display !== "none" && st.visibility !== "hidden" ? r : null;
        };
        const inViewport = (r) => r.top >= 0 && r.bottom <= innerHeight;
        const priceRe = /([$\u20ac\u00a3])\\s*[0-9,]+\\.?[0-9]{0,2}/;
        const soldOutRe = /\\b(?:sold out|out of stock|currently unavailable|unavailable)\\b/i;
        const maxScanY = Math.max(innerHeight * 1.5, 1400);

        let belowFoldPrice = null;
        for (const el of document.querySelectorAll("span, div, p, b, strong, ins")) {
            const txt = (el.innerText || "").trim();
            if (txt.length > 0 && txt.length < 40 && priceRe.test(txt) && !isNonProduct(el)) {
                const r = isVisible(el);
                if (!r) continue;
                if (inViewport(r)) {
                    anchored = true;
                    break;
                }
                if (!belowFoldPrice && r.top > 0 && r.top + scrollY <= maxScanY) {
                    belowFoldPrice = el;
                }
            }
        }
        if (!anchored) {
            for (const el of document.querySelectorAll("button, a, span, div, p, b, strong")) {
                const txt = (el.innerText || "").trim();
                if (txt.length > 0 && txt.length < 60 && soldOutRe.test(txt) && !isNonProduct(el)) {
                    const r = isVisible(el);
                    if (r && inViewport(r)) {
                        anchored = true;
                        break;
                    }
                }
            }
        }
        if (!anchored && belowFoldPrice) {
            belowFoldPrice.scrollIntoView({ block: "center", inline: "nearest" });
            scrolled = true;
            anchored = true;
        }
    }
    if (!anchored && scrollPixels) { window.scrollBy(0, scrollPixels); scrolled = true; }
    return { acted: acted || scrolled };
}"""

# Read-only DOM extraction run concurrently with Page.captureScreenshot after page preparation.
EXTRACT_PAGE_JS = """(selector) => {
    const text = document.body ? document.body.innerText.replace(/\\s+/g, " ").trim() : "";
    const title = document.title || "";
    let selectorText = "";
    if (selector) {
        try {
            const node = document.querySelector(selector);
            if (node) selectorText = (node.innerText || "").replace(/\\s+/g, " ").trim();
        } catch {}
    }
    const jsonLdScripts = Array.from(document.querySelectorAll('script[type="application/ld+json"]'))
        .map((s) => s.textContent || "").filter(Boolean);
    const metaTags = {};
    for (const m of document.querySelectorAll("meta")) {
        const key = (m.getAttribute("property") || m.getAttribute("name") || "").trim().toLowerCase();
        const val = (m.getAttribute("content") || "").trim();
        if (key && val && !(key in metaTags)) metaTags[key] = val;
    }
    const microdata = {};
    for (const prop of ["price", "priceCurrency", "availability"]) {
        const node = document.querySelector(`[itemprop="${prop}"]`);
        if (node) {
            const val = (node.getAttribute("content") || node.getAttribute("href") || node.textContent || "").trim();
            if (val) microdata[prop] = val;
        }
    }
    return { text, title, selectorText, jsonLdScripts, metaTags, microdata };
}"""

BLOCKED_TRACKER_DOMAINS = {
    "google-analytics.com",
    "www.google-analytics.com",
    "googletagmanager.com",
    "www.googletagmanager.com",
    "doubleclick.net",
    "connect.facebook.net",
    "analytics.tiktok.com",
    "bat.bing.com",
    "hotjar.com",
    "static.hotjar.com",
    "segment.io",
    "api.segment.io",
    "mixpanel.com",
    "fullstory.com",
}

BLOCKED_PAGE_PHRASES = extract_http.BLOCKED_PAGE_PHRASES
MIN_SCREENSHOT_BYTES = 5_000
MIN_IMAGE_VARIANCE = 50.0
MIN_CONTENT_WORDS = extract_http.MIN_CONTENT_WORDS
ATTEMPTS = 2
RETRY_DELAY_SECONDS = 3
DNS_ATTEMPTS = 2
VIEWPORT_WIDTH = 1280
VIEWPORT_HEIGHT = 900
_dns_limit = asyncio.Semaphore(8)


class _Connection:
    client: CDPClient | None = None
    user_agent: str = extract_http.DEFAULT_HTTP_UA
    lock = asyncio.Lock()


_conn = _Connection()


@dataclass
class Capture:
    screenshot: bytes
    text: str
    title: str = ""
    selector_text: str = ""  # text of the item's CSS selector match, when it has one
    structured: ai.Extraction | None = None
    structured_method: str | None = None


class ScrapeError(Exception):
    def __init__(self, message: str, capture: Capture | None = None):
        super().__init__(message)
        self.capture = capture  # what the browser saw, when a page loaded but was rejected


def browserless_url(base_url: str) -> str:
    """Append Browserless options from BROWSERLESS_* env vars as query parameters."""
    env = get_env()
    params: dict[str, str] = {}
    if env.browserless_token:
        params["token"] = env.browserless_token
    if env.browserless_block_ads:
        params["blockAds"] = "true"

    launch: dict[str, Any] = {}
    if env.browserless_stealth:
        launch["stealth"] = True
    if env.browserless_headless:
        headless = env.browserless_headless
        launch["headless"] = {"true": True, "false": False}.get(headless.lower(), headless)
    viewport = {
        k: v
        for k, v in (("width", env.browserless_viewport_width), ("height", env.browserless_viewport_height))
        if v is not None
    }
    if viewport:
        launch["defaultViewport"] = viewport
    if launch:
        params["launch"] = json.dumps(launch, separators=(",", ":"))
    if not params:
        return base_url
    parsed = urlparse(base_url)
    query = "&".join(filter(None, [parsed.query, urlencode(params)]))
    return urlunparse(parsed._replace(query=query))


async def _resolve_ws_url(base_url: str) -> str:
    """Plain headless Chrome needs its per-session WebSocket URL from /json/version; Browserless doesn't."""
    parsed = urlparse(base_url)
    if parsed.path in {"/chromium", "/chrome", "/webdriver"} or parsed.path.startswith("/devtools/browser/"):
        return base_url
    scheme = "https" if parsed.scheme == "wss" else "http"
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            response = await client.get(f"{scheme}://{parsed.netloc}/json/version")
        return response.json()["webSocketDebuggerUrl"]
    except Exception:
        return base_url


def _connection_failure(exc: Exception) -> str:
    """Summarize a connection error without echoing text that may contain the token."""
    message = str(exc).lower()
    for needles, reason in [
        (("500 internal server error",), "server returned HTTP 500 (check BROWSERLESS_* launch options)"),
        (("401", "403", "unauthorized", "authentication"), "authentication was rejected"),
        (("timed out", "timeout"), "connection timed out"),
        (("connection refused", "econnrefused"), "connection was refused"),
        (("name or service not known", "could not resolve", "dns"), "DNS resolution failed"),
    ]:
        if any(needle in message for needle in needles):
            return reason
    return type(exc).__name__


async def start() -> CDPClient:
    async with _conn.lock:
        if _conn.client and _conn.client.is_connected:
            return _conn.client
        await _close()
        ws_url = await _resolve_ws_url(browserless_url(get_env().browserless_url))
        logger.info("Connecting to browser at %s", redact(ws_url))
        try:
            _conn.client = await CDPClient.connect(ws_url)
            with suppress(Exception):
                version = await _conn.client.send("Browser.getVersion", timeout=5.0)
                if raw_ua := version.get("userAgent"):
                    _conn.user_agent = raw_ua.replace("HeadlessChrome", "Chrome")
        except Exception as exc:
            await _close()
            raise ScrapeError(f"Could not connect to browser at {redact(ws_url)}: {_connection_failure(exc)}") from None
        return _conn.client


async def stop() -> None:
    async with _conn.lock:
        await _close()


async def _close() -> None:
    if _conn.client:
        with suppress(Exception):
            await _conn.client.close()
    _conn.client = None


async def capture(
    url: str, *, selector: str | None = None, scroll_pixels: int = 0, timeout_ms: int = 90_000
) -> Capture:
    """Load a page and return its screenshot and visible text, retrying once on failure."""
    try:
        await validate_url_async(url)
    except UnsafeURLError as exc:
        raise ScrapeError(f"Blocked URL: {exc}") from None

    for attempt in range(1, ATTEMPTS):
        try:
            return await _capture_once(url, selector, scroll_pixels, timeout_ms)
        except ScrapeError as exc:
            logger.info("Capture attempt %d failed for %s: %s; retrying", attempt, redact(url), exc)
            await asyncio.sleep(RETRY_DELAY_SECONDS)
    return await _capture_once(url, selector, scroll_pixels, timeout_ms)


async def _check_request_url(url: str, reported: set[str], resource_type: str | None = None) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if (
        resource_type in {"Font", "Media"}
        or host in BLOCKED_TRACKER_DOMAINS
        or any(host.endswith(f".{d}") for d in BLOCKED_TRACKER_DOMAINS)
    ):
        return False
    if parsed.scheme in {"data", "blob", "about"}:
        return True

    async with _dns_limit:
        for attempt in range(DNS_ATTEMPTS):
            try:
                await validate_url_async(url)
                return True
            except UnresolvableHostError as exc:
                if attempt + 1 < DNS_ATTEMPTS:
                    await asyncio.sleep(0.1)
                    continue
                logger.debug("Skipped browser request to %s: %s", _origin(url), exc)
                return False
            except UnsafeURLError as exc:
                origin = _origin(url)
                level = logging.DEBUG if origin in reported else logging.WARNING
                reported.add(origin)
                logger.log(level, "Blocked browser request to %s: %s", origin, exc)
                return False
    return False


async def _configure_session(
    client: CDPClient, session_id: str, reported: set[str]
) -> tuple[asyncio.Event, asyncio.Event]:
    await asyncio.gather(
        client.send("Page.enable", session_id=session_id),
        client.send("Network.enable", session_id=session_id),
        client.send(
            "Emulation.setDeviceMetricsOverride",
            {"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT, "deviceScaleFactor": 1, "mobile": False},
            session_id=session_id,
        ),
        client.send("Emulation.setUserAgentOverride", {"userAgent": _conn.user_agent}, session_id=session_id),
        client.send(
            "Network.setExtraHTTPHeaders", {"headers": {"Referer": "https://www.google.com/"}}, session_id=session_id
        ),
        client.send("Page.addScriptToEvaluateOnNewDocument", {"source": STEALTH_INIT_JS}, session_id=session_id),
    )
    with suppress(CDPError):
        await client.send("Network.setBypassServiceWorker", {"bypass": True}, session_id=session_id)

    inflight: set[str] = set()
    quiet_event, dom_loaded = asyncio.Event(), asyncio.Event()
    quiet_event.set()

    def on_req(params: dict[str, Any]) -> None:
        inflight.add(params.get("requestId", ""))
        quiet_event.clear()

    def on_done(params: dict[str, Any]) -> None:
        inflight.discard(params.get("requestId", ""))
        if not inflight:
            quiet_event.set()

    async def on_paused(params: dict[str, Any]) -> None:
        req_id = params["requestId"]
        req_url = (params.get("request") or {}).get("url", "")
        with suppress(CDPError):
            if await _check_request_url(req_url, reported, params.get("resourceType")):
                await client.send("Fetch.continueRequest", {"requestId": req_id}, session_id=session_id)
            else:
                await client.send(
                    "Fetch.failRequest",
                    {"requestId": req_id, "errorReason": "BlockedByClient"},
                    session_id=session_id,
                )

    client.on("Page.domContentEventFired", lambda _: dom_loaded.set(), session_id=session_id)
    client.on("Network.requestWillBeSent", on_req, session_id=session_id)
    client.on("Network.loadingFinished", on_done, session_id=session_id)
    client.on("Network.loadingFailed", on_done, session_id=session_id)
    client.on("Fetch.requestPaused", on_paused, session_id=session_id)
    await client.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]}, session_id=session_id)
    return dom_loaded, quiet_event


async def _capture_screenshot(client: CDPClient, session_id: str) -> bytes:
    try:
        shot = await client.send("Page.captureScreenshot", {"format": "webp", "quality": 85}, session_id=session_id)
    except CDPError:
        shot = await client.send("Page.captureScreenshot", {"format": "png"}, session_id=session_id)
    return base64.b64decode(shot["data"])


async def _run_page_capture(
    client: CDPClient,
    session_id: str,
    url: str,
    *,
    selector: str | None,
    scroll_pixels: int,
    timeout_ms: int,
    dom_loaded: asyncio.Event,
    quiet_event: asyncio.Event,
) -> Capture:
    nav_timeout = max(5.0, timeout_ms / 1000.0)
    nav_res = await client.send("Page.navigate", {"url": url}, session_id=session_id, timeout=nav_timeout)
    if err_text := nav_res.get("errorText"):
        raise ScrapeError(f"Page failed to load: {err_text}")

    with suppress(TimeoutError):
        await asyncio.wait_for(dom_loaded.wait(), timeout=nav_timeout)
    with suppress(TimeoutError):
        await asyncio.wait_for(quiet_event.wait(), timeout=4.0)
    await asyncio.sleep(0.15)

    prep_arg = json.dumps({"selector": selector, "scrollPixels": scroll_pixels})
    prep_res = await client.send(
        "Runtime.evaluate",
        {"expression": f"({PREPARE_PAGE_JS})({prep_arg})", "returnByValue": True},
        session_id=session_id,
    )
    if ((prep_res.get("result") or {}).get("value") or {}).get("acted"):
        await asyncio.sleep(0.20)

    ext_res, raw_shot = await asyncio.gather(
        client.send(
            "Runtime.evaluate",
            {"expression": f"({EXTRACT_PAGE_JS})({json.dumps(selector)})", "returnByValue": True},
            session_id=session_id,
        ),
        _capture_screenshot(client, session_id),
    )
    page_data = (ext_res.get("result") or {}).get("value") or {}
    text, title, selector_text = (
        page_data.get("text", ""),
        page_data.get("title", ""),
        page_data.get("selectorText", ""),
    )
    structured, structured_method = extract_http.parse_structured_from_dom(
        url=url,
        jsonld_scripts=page_data.get("jsonLdScripts") or [],
        meta_tags=page_data.get("metaTags") or {},
        microdata=page_data.get("microdata") or {},
        selector_text=selector_text,
        page_text=text,
    )
    return Capture(raw_shot, text, title, selector_text, structured, structured_method)


async def _capture_once(url: str, selector: str | None, scroll_pixels: int, timeout_ms: int) -> Capture:
    client = await start()
    context_id: str | None = None
    session_id: str | None = None

    try:
        ctx_res = await client.send("Target.createBrowserContext", {"disposeOnDetach": True})
        context_id = ctx_res["browserContextId"]
        target_res = await client.send("Target.createTarget", {"url": "about:blank", "browserContextId": context_id})
        attach_res = await client.send("Target.attachToTarget", {"targetId": target_res["targetId"], "flatten": True})
        session_id = attach_res["sessionId"]

        dom_loaded, quiet_event = await _configure_session(client, session_id, set())
        result = await _run_page_capture(
            client,
            session_id,
            url,
            selector=selector,
            scroll_pixels=scroll_pixels,
            timeout_ms=timeout_ms,
            dom_loaded=dom_loaded,
            quiet_event=quiet_event,
        )
    except ScrapeError:
        raise
    except (CDPError, Exception) as exc:
        raise ScrapeError(f"Browser error: {_first_line(exc)}") from None
    finally:
        if session_id:
            client.remove_session_listeners(session_id)
        if context_id:
            with suppress(Exception):
                await client.send("Target.disposeBrowserContext", {"browserContextId": context_id}, timeout=5.0)

    if problem := await asyncio.to_thread(content_problem, result.screenshot, result.text):
        raise ScrapeError(problem, result)
    return result


def _first_line(exc: Exception) -> str:
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


def _origin(url: str) -> str:
    parsed = urlparse(redact(url))
    return f"{parsed.scheme}://{parsed.netloc}"


def product_name(title: str) -> str | None:
    """Guess a product name from a page title such as 'Acme K65 Keyboard | Acme Store'."""
    parts = re.split(r"\s+[|\-\u2013\u2014:\u00b7]\s+|:\s+", " ".join(title.split()))
    return max(parts, key=len)[:200] or None


def content_problem(screenshot: bytes, text: str) -> str | None:
    """Detect blank, error, and bot-check pages."""
    if len(screenshot) < MIN_SCREENSHOT_BYTES:
        return "Page looks blank"
    with Image.open(io.BytesIO(screenshot)) as image:
        image.thumbnail((256, 256))
        if ImageStat.Stat(image.convert("L")).var[0] < MIN_IMAGE_VARIANCE:
            return "Page looks blank"
    lowered = text.lower()
    if len(text.split()) < MIN_CONTENT_WORDS:
        for phrase in BLOCKED_PAGE_PHRASES:
            if phrase in lowered:
                return f"The site blocked the page ('{phrase}')"
    return None
