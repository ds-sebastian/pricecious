"""Tier 0 fast HTTP fetcher and structured data extractor (JSON-LD, OpenGraph, Microdata, CSS selector)."""

import json
import logging
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin

import httpx
import json_repair
from selectolax.lexbor import LexborHTMLParser

from app.ai import Extraction, infer_currency, parse_price
from app.urls import UnsafeURLError, redact, validate_url_async

logger = logging.getLogger(__name__)

MIN_CONTENT_WORDS = 100
MAX_REDIRECTS = 8
DEFAULT_HTTP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
)
BLOCKED_PAGE_PHRASES = [
    "access denied",
    "please verify you are a human",
    "are you a robot",
    "captcha",
    "blocked",
    "unusual traffic",
    "enable javascript",
    "please enable cookies",
    "unable to display the requested page",
]
_IN_STOCK = ("instock", "in_stock", "in stock", "limitedavailability", "onlineonly", "preorder", "available")
_OUT_STOCK = ("outofstock", "out_of_stock", "out of stock", "soldout", "sold out", "discontinued", "oos")


class _ClientState:
    client: httpx.AsyncClient | None = None


_http = _ClientState()


async def start() -> httpx.AsyncClient:
    if _http.client is None or _http.client.is_closed:
        _http.client = httpx.AsyncClient(http2=True, follow_redirects=False, timeout=15.0)
    return _http.client


async def stop() -> None:
    if _http.client is not None and not _http.client.is_closed:
        await _http.client.aclose()
    _http.client = None


async def _get_client() -> httpx.AsyncClient:
    return await start()


@dataclass
class HttpCapture:
    not_modified: bool = False
    etag: str | None = None
    last_modified: str | None = None
    title: str = ""
    text: str = ""
    selector_text: str = ""
    extraction: Extraction | None = None
    method: str | None = None


def _parse_availability(raw: Any) -> bool | None:
    if not raw:
        return None
    norm = str(raw).strip().lower().replace("https://schema.org/", "").replace("http://schema.org/", "")
    if any(tok in norm for tok in _OUT_STOCK):
        return False
    return True if any(tok in norm for tok in _IN_STOCK) else None


def _to_price(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value >= 0 else None
    return parse_price(value) if isinstance(value, str) else None


def _valid_currency(raw: Any) -> str | None:
    code = raw.strip().upper() if isinstance(raw, str) else ""
    return code if re.fullmatch(r"[A-Z]{3}", code) else None


def _first_meta(meta: dict[str, str], *keys: str) -> str | None:
    return next((val for key in keys if (val := meta.get(key))), None)


def _collect_offers(node: Any, out: list[dict[str, Any]]) -> None:
    if isinstance(node, list):
        for item in node:
            _collect_offers(item, out)
        return
    if not isinstance(node, dict):
        return
    node_type = node.get("@type")
    types = {t.lower() for t in node_type} if isinstance(node_type, list) else {str(node_type or "").lower()}
    if "offer" in types or "aggregateoffer" in types or "price" in node or "lowPrice" in node:
        out.append(node)
    for key in ("offers", "@graph", "mainEntity", "itemOffered"):
        if key in node:
            _collect_offers(node[key], out)


def _parse_offer(
    offer: dict[str, Any], lists: tuple[list[float], list[float], list[float], list[str], list[bool]]
) -> None:
    prices, highs, regulars, currencies, stocks = lists
    if cur := _valid_currency(offer.get("priceCurrency")):
        currencies.append(cur)
    if (avail := _parse_availability(offer.get("availability"))) is not None:
        stocks.append(avail)
    low, high, price = (
        _to_price(offer.get("lowPrice")),
        _to_price(offer.get("highPrice")),
        _to_price(offer.get("price")),
    )
    spec_obj = offer.get("priceSpecification")
    if price is None and isinstance(spec_obj, dict):
        price = _to_price(spec_obj.get("price"))
        if cur := _valid_currency(spec_obj.get("priceCurrency")):
            currencies.append(cur)
    elif isinstance(spec_obj, list):
        for spec in spec_obj:
            if not isinstance(spec, dict) or (sp := _to_price(spec.get("price"))) is None:
                continue
            ptype = str(spec.get("priceType", "")).lower()
            if "listprice" in ptype or "strikethrough" in ptype:
                regulars.append(sp)
            elif price is None:
                price = sp
    if (chosen := low if low is not None else price) is not None:
        prices.append(chosen)
    if high is not None:
        highs.append(high)


def _extract_from_jsonld(scripts: list[str], url: str) -> Extraction | None:
    offers: list[dict[str, Any]] = []
    for entry in scripts:
        if not (text := entry.strip()):
            continue
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            try:
                parsed = json_repair.loads(text)
            except Exception:
                continue
        if isinstance(parsed, (dict, list)):
            _collect_offers(parsed, offers)
    if not offers:
        return None

    prices, highs, regulars, currencies, stocks = [], [], [], [], []
    lists = (prices, highs, regulars, currencies, stocks)
    for offer in offers:
        _parse_offer(offer, lists)

    best = min(prices) if prices else None
    price_high = max(highs) if highs else (max(prices) if len(prices) > 1 else None)
    reg = max(regulars) if regulars else None
    in_stock = True if True in stocks else (False if False in stocks else None)
    if best is None and in_stock is not False:
        return None
    return Extraction(
        price=best,
        price_high=price_high if best is not None and price_high is not None and price_high > best else None,
        regular_price=reg if best is not None and reg is not None and reg > best else None,
        currency=currencies[0] if currencies else infer_currency(url),
        in_stock=in_stock,
        price_confidence=0.95 if best is not None else 0.0,
        in_stock_confidence=0.90 if in_stock is not None else 0.0,
    )


def _extract_from_meta(meta: dict[str, str], url: str) -> Extraction | None:
    price = next(
        (p for k in ("product:price:amount", "og:price:amount", "price") if (p := _to_price(meta.get(k))) is not None),
        None,
    )
    currency = _valid_currency(_first_meta(meta, "product:price:currency", "og:price:currency", "pricecurrency"))
    in_stock = next(
        (
            s
            for k in ("product:availability", "og:availability", "availability")
            if (s := _parse_availability(meta.get(k))) is not None
        ),
        None,
    )
    if price is None and in_stock is not False:
        return None
    return Extraction(
        price=price,
        currency=currency or infer_currency(url),
        in_stock=in_stock,
        price_confidence=0.90 if price is not None else 0.0,
        in_stock_confidence=0.85 if in_stock is not None else 0.0,
    )


def _extract_from_microdata(microdata: dict[str, str], url: str) -> Extraction | None:
    price, in_stock = _to_price(microdata.get("price")), _parse_availability(microdata.get("availability"))
    if price is None and in_stock is not False:
        return None
    return Extraction(
        price=price,
        currency=_valid_currency(microdata.get("priceCurrency")) or infer_currency(url),
        in_stock=in_stock,
        price_confidence=0.88 if price is not None else 0.0,
        in_stock_confidence=0.85 if in_stock is not None else 0.0,
    )


def _infer_stock_from_text(text: str) -> bool | None:
    lowered = text.lower()
    if any(p in lowered for p in ("out of stock", "sold out", "currently unavailable")):
        return False
    return (
        True
        if any(p in lowered for p in ("add to cart", "add to bag", "add to basket", "in stock", "buy now"))
        else None
    )


def parse_structured_from_dom(
    *,
    url: str,
    jsonld_scripts: list[str],
    meta_tags: dict[str, str],
    microdata: dict[str, str] | None = None,
    selector_text: str = "",
    page_text: str = "",
) -> tuple[Extraction | None, str | None]:
    """Extract price/stock from structured DOM payloads in priority order."""
    if ext := _extract_from_jsonld(jsonld_scripts, url):
        return ext, "json_ld"
    if ext := _extract_from_meta(meta_tags, url):
        return ext, "opengraph"
    if microdata and (ext := _extract_from_microdata(microdata, url)):
        return ext, "microdata"
    if selector_text and (price := parse_price(selector_text)) is not None:
        in_stock = _infer_stock_from_text(selector_text) or _infer_stock_from_text(page_text)
        return (
            Extraction(
                price=price,
                currency=infer_currency(url),
                in_stock=in_stock,
                price_confidence=0.85,
                in_stock_confidence=0.75 if in_stock is not None else 0.0,
            ),
            "selector",
        )
    return None, None


def is_blocked_html(text: str) -> bool:
    if len(text.split()) >= MIN_CONTENT_WORDS:
        return False
    lowered = text.lower()
    return any(phrase in lowered for phrase in BLOCKED_PAGE_PHRASES)


def parse_structured_html(html: str, *, url: str, selector: str | None = None) -> HttpCapture | None:
    tree = LexborHTMLParser(html)
    title_node = tree.css_first("title")
    title = " ".join(title_node.text().split()) if title_node else ""
    jsonld_scripts = [node.text() for node in tree.css('script[type="application/ld+json"]') if node.text()]

    meta_tags: dict[str, str] = {}
    for node in tree.css("meta"):
        attrs = node.attributes
        key = (attrs.get("property") or attrs.get("name") or "").strip().lower()
        if key and (content := (attrs.get("content") or "").strip()) and key not in meta_tags:
            meta_tags[key] = content

    microdata: dict[str, str] = {}
    for prop in ("price", "priceCurrency", "availability"):
        if node := tree.css_first(f'[itemprop="{prop}"]'):
            val = node.attributes.get("content") or node.attributes.get("href") or node.text()
            if val and val.strip():
                microdata[prop] = val.strip()

    selector_text = ""
    if selector:
        try:
            if node := tree.css_first(selector):
                selector_text = " ".join(node.text().split())
        except Exception:
            selector_text = ""

    for tag in tree.css("script, style, noscript"):
        tag.decompose()
    visible_text = " ".join(tree.body.text().split()) if tree.body else ""
    if is_blocked_html(visible_text):
        return None

    extraction, method = parse_structured_from_dom(
        url=url,
        jsonld_scripts=jsonld_scripts,
        meta_tags=meta_tags,
        microdata=microdata,
        selector_text=selector_text,
        page_text=visible_text,
    )
    if extraction is None:
        return None
    return HttpCapture(
        title=title, text=visible_text, selector_text=selector_text, extraction=extraction, method=method
    )


async def _fetch_with_redirects(
    client: httpx.AsyncClient, url: str, headers: dict[str, str], timeout: float
) -> tuple[httpx.Response, str] | None:
    current_url = url
    req_headers = dict(headers)
    for _ in range(MAX_REDIRECTS + 1):
        try:
            response = await client.get(current_url, headers=req_headers, timeout=timeout)
        except httpx.HTTPError as exc:
            logger.debug("Tier-0 HTTP error for %s: %s", redact(current_url), exc)
            return None
        if response.status_code not in {301, 302, 303, 307, 308}:
            return response, current_url
        if not (location := response.headers.get("location")):
            return None
        next_url = urljoin(current_url, location)
        try:
            await validate_url_async(next_url)
        except UnsafeURLError as exc:
            logger.warning("Tier-0 blocked unsafe redirect to %s: %s", redact(next_url), exc)
            return None
        current_url = next_url
        req_headers.pop("If-None-Match", None)
        req_headers.pop("If-Modified-Since", None)
    return None


async def fetch_structured(
    url: str,
    *,
    selector: str | None = None,
    etag: str | None = None,
    last_modified: str | None = None,
    timeout_ms: int = 15_000,
) -> HttpCapture | None:
    """Attempt fast Tier-0 HTTP fetch + structured data extraction with SSRF-safe redirects."""
    try:
        await validate_url_async(url)
    except UnsafeURLError as exc:
        logger.debug("Tier-0 blocked unsafe URL %s: %s", redact(url), exc)
        return None

    headers = {
        "User-Agent": DEFAULT_HTTP_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.google.com/",
    }
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified

    client = await _get_client()
    fetched = await _fetch_with_redirects(client, url, headers, max(2.0, min(timeout_ms / 1000.0, 20.0)))
    if fetched is None:
        return None
    response, final_url = fetched
    resp_etag, resp_last_mod = response.headers.get("etag"), response.headers.get("last-modified")
    if response.status_code == 304:
        return HttpCapture(not_modified=True, etag=resp_etag or etag, last_modified=resp_last_mod or last_modified)

    content_type = response.headers.get("content-type", "").lower()
    if response.status_code != 200 or (content_type and "html" not in content_type and "xml" not in content_type):
        return None

    capture = parse_structured_html(response.text, url=final_url, selector=selector)
    if capture is not None:
        capture.etag, capture.last_modified = resp_etag, resp_last_mod
    return capture
