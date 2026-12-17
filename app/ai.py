"""Price and stock extraction from a page screenshot with a vision model (direct httpx adapters)."""

import asyncio
import base64
import io
import json
import logging
import os
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx
import json_repair
from PIL import Image
from pydantic import BaseModel, ValidationError, field_validator, model_validator

from app.settings import AppSettings

logger = logging.getLogger(__name__)

MAX_IMAGE_SIZE = 1024
TEXT_CONTEXT_CHARS = 1500
OLLAMA_DEFAULT_BASE = "http://ollama:11434"
OPENAI_DEFAULT_BASE = "https://api.openai.com/v1"
OPENROUTER_DEFAULT_BASE = "https://openrouter.ai/api/v1"
ANTHROPIC_DEFAULT_BASE = "https://api.anthropic.com"
GEMINI_DEFAULT_BASE = "https://generativelanguage.googleapis.com"
ANTHROPIC_VERSION = "2023-06-01"

PROMPT = """Extract the product's price and stock status from the screenshot.

Ignore popups, cookie banners and signup offers that cover part of the page; read the product details behind them.

PRICE
- Use the main current price of this product. Ignore prices of other, recommended, or "best seller" products.
- If this product has no price shown (e.g. sold out), return null rather than picking a price from another product.
- If a price range is shown (e.g. options not yet chosen), use the lowest as price and the highest as price_high.
- If a crossed-out, "was" or original price is shown, put its lowest value in regular_price.
- Return plain numbers without currency symbols, or null.

PROMOTION
- The name of a sale or promotion on this product right now, as shown ("Limited Time Offer", "20% off", "Clearance").
- Ignore site-wide banners such as free shipping, signup discounts or financing offers. Otherwise null.

STOCK
- true: "Add to Cart", "Buy Now", "In Stock", "Available"
- false: "Out of Stock", "Sold Out", "Unavailable", "Notify Me"
- null: unclear or not shown

CONFIDENCE (0.0 to 1.0): 0.9+ very certain, 0.5-0.8 moderately certain, below 0.5 unsure.

Respond ONLY with JSON:
{{"price": <number or null>, "price_high": <number or null>, "regular_price": <number or null>, \
"promotion": <text or null>, "currency": "{currency}", "in_stock": <true, false, or null>, \
"price_confidence": <0.0-1.0>, "in_stock_confidence": <0.0-1.0>}}"""

_RELEVANT_TEXT = re.compile(
    r"[$€£¥]|\d[\d.,]*\s?(?:usd|eur|gbp|cad)\b|price|cost|sale|msrp|save|discount|add to (?:cart|bag|basket)"
    r"|buy now|purchase|order now|in stock|out of stock|available|sold out|notify me|pre-order|ships|delivery"
    r"|get it by",
    re.IGNORECASE,
)

_TLD_CURRENCY = {
    tld: currency
    for currency, tlds in {
        "GBP": "uk co.uk org.uk",
        "EUR": "eu de fr es it nl be at pt ie fi gr",
        "JPY": "jp co.jp",
        "KRW": "kr co.kr",
        "INR": "in co.in",
        "AUD": "au com.au",
        "BRL": "br com.br",
        "MXN": "mx com.mx",
        "TRY": "tr com.tr",
        "NZD": "nz co.nz",
        "ZAR": "za co.za",
        "CNY": "cn",
        "CAD": "ca",
        "SEK": "se",
        "NOK": "no",
        "DKK": "dk",
        "CHF": "ch",
        "PLN": "pl",
        "CZK": "cz",
        "RUB": "ru",
        "SGD": "sg",
        "HKD": "hk",
        "TWD": "tw",
        "THB": "th",
        "MYR": "my",
        "ILS": "il",
        "AED": "ae",
        "SAR": "sa",
    }.items()
    for tld in tlds.split()
}

MODEL_PRICING_PER_M: list[tuple[str, tuple[float, float]]] = [
    ("gpt-5-mini", (0.25, 2.00)),
    ("gpt-5-nano", (0.05, 0.40)),
    ("gpt-5", (1.25, 10.00)),
    ("gpt-4o-mini", (0.15, 0.60)),
    ("gpt-4o", (2.50, 10.00)),
    ("o4-mini", (1.10, 4.40)),
    ("o3-mini", (1.10, 4.40)),
    ("o3", (2.00, 8.00)),
    ("claude-haiku-4-5", (0.80, 4.00)),
    ("claude-3-5-haiku", (0.80, 4.00)),
    ("claude-sonnet-4", (3.00, 15.00)),
    ("claude-3-7-sonnet", (3.00, 15.00)),
    ("claude-3-5-sonnet", (3.00, 15.00)),
    ("claude-opus-4", (15.00, 75.00)),
    ("gemini-2.5-flash-lite", (0.075, 0.30)),
    ("gemini-2.5-flash", (0.15, 0.60)),
    ("gemini-2.0-flash", (0.10, 0.40)),
    ("gemini-2.5-pro", (1.25, 10.00)),
]

THINKING_BUDGETS = {"low": 1024, "medium": 2048, "high": 4096}

_EXTRACTION_FIELDS: dict[str, tuple[str, bool]] = {
    "price": ("number", True),
    "price_high": ("number", True),
    "regular_price": ("number", True),
    "promotion": ("string", True),
    "currency": ("string", True),
    "in_stock": ("boolean", True),
    "price_confidence": ("number", False),
    "in_stock_confidence": ("number", False),
}


class _ClientState:
    client: httpx.AsyncClient | None = None


_http = _ClientState()


async def start() -> httpx.AsyncClient:
    if _http.client is None or _http.client.is_closed:
        _http.client = httpx.AsyncClient(http2=True, timeout=60.0)
    return _http.client


async def stop() -> None:
    if _http.client is not None and not _http.client.is_closed:
        await _http.client.aclose()
    _http.client = None


async def _get_client() -> httpx.AsyncClient:
    return await start()


@dataclass
class AIUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0


@dataclass
class AIResponse:
    content: str
    usage: AIUsage = field(default_factory=AIUsage)
    finish_reason: str | None = None


@dataclass(frozen=True)
class _CallReq:
    provider: str
    base_url: str
    api_key: str
    model: str
    prompt: str
    image_b64: str
    settings: AppSettings
    thinking: dict[str, Any]
    json_mode: bool


class ExtractionError(Exception):
    pass


class Extraction(BaseModel):
    price: float | None = None
    price_high: float | None = None
    regular_price: float | None = None
    promotion: str | None = None
    currency: str | None = None
    in_stock: bool | None = None
    price_confidence: float = 0.0
    in_stock_confidence: float = 0.0

    @field_validator("price_confidence", "in_stock_confidence", mode="before")
    @classmethod
    def _clamp(cls, value):
        return 0.0 if value is None else max(0.0, min(1.0, float(value)))

    @field_validator("currency", mode="before")
    @classmethod
    def _currency(cls, value):
        code = value.strip().upper() if isinstance(value, str) else ""
        return code if re.fullmatch(r"[A-Z]{3}", code) else None

    @model_validator(mode="before")
    @classmethod
    def _split_range(cls, data):
        if isinstance(data, dict):
            price = data.get("price")
            low, high = parse_range(price) if isinstance(price, str) else (None, None)
            if isinstance(price, list):
                numbers = sorted(n for n in (parse_price(str(p)) for p in price) if n is not None)
                low, high = (numbers[0], numbers[-1]) if numbers else (None, None)
            if high is not None:
                data = data | {"price": low, "price_high": data.get("price_high") or high}
        return data

    @field_validator("price", "price_high", "regular_price", mode="before")
    @classmethod
    def _price(cls, value):
        return parse_price(value) if isinstance(value, str) else value

    @field_validator("promotion", mode="before")
    @classmethod
    def _promotion(cls, value):
        text = " ".join(value.split())[:60] if isinstance(value, str) else ""
        return text if text.lower() not in {"", "null", "none", "n/a"} else None

    @model_validator(mode="after")
    def _consistent(self):
        if self.price is None or (self.price_high is not None and self.price_high <= self.price):
            self.price_high = None
        if self.price is None or (self.regular_price is not None and self.regular_price <= self.price):
            self.regular_price = None
        return self

    @field_validator("in_stock", mode="before")
    @classmethod
    def _stock(cls, value):
        if not isinstance(value, str):
            return value
        value = value.strip().lower()
        if value in {"true", "yes", "in stock", "available", "1"}:
            return True
        return False if value in {"false", "no", "out of stock", "unavailable", "0"} else None


def parse_range(text: str) -> tuple[float | None, float | None]:
    """'$1,799 - $2,048' -> (1799.0, 2048.0); a single price -> (price, None)."""
    parts = re.split(r"\s*(?:-|\u2013|\u2014|\bto\b)\s*(?=\D{0,3}\d)", text.strip(), maxsplit=1)
    numbers = [p for part in parts if (p := parse_price(part)) is not None]
    if len(parts) == 2 and len(numbers) == 2:
        return min(numbers), max(numbers)
    return parse_price(text), None


def parse_price(text: str) -> float | None:
    """Parse '$1,234.56', '1.234,56 EUR', '12,99' and friends."""
    digits = re.sub(r"[^\d.,]", "", text)
    if not re.search(r"\d", digits):
        return None
    decimal = max(digits.rfind("."), digits.rfind(","))
    if decimal != -1:
        sep = digits[decimal]
        if digits.count(sep) > 1 or (sep == "," and "." not in digits and len(digits) - decimal - 1 == 3):
            decimal = -1
    if decimal == -1:
        return float(re.sub(r"\D", "", digits))
    whole = re.sub(r"\D", "", digits[:decimal]) or "0"
    return float(f"{whole}.{digits[decimal + 1 :]}")


def infer_currency(url: str) -> str:
    labels = (urlparse(url).hostname or "").lower().split(".")
    for size in (2, 1):
        if len(labels) > size and (currency := _TLD_CURRENCY.get(".".join(labels[-size:]))):
            return currency
    return "USD"


def relevant_text(text: str, limit: int = TEXT_CONTEXT_CHARS, window: int = 100) -> str:
    """Keep only the parts of the page text near price and stock keywords."""
    spans: list[list[int]] = []
    for match in _RELEVANT_TEXT.finditer(text):
        start, end = max(0, match.start() - window), min(len(text), match.end() + window)
        if spans and start <= spans[-1][1] + 50:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([start, end])
    if not spans:
        return text[:limit]
    return " ... ".join(text[start:end].strip() for start, end in spans)[:limit]


def build_prompt(
    url: str,
    page_text: str | None = None,
    custom_prompt: str | None = None,
    last_price: float | None = None,
    item_name: str | None = None,
) -> str:
    currency = infer_currency(url)
    sections = [PROMPT.format(currency=currency)]
    if item_name and (cleaned_name := " ".join(item_name.split())):
        sections.append(
            f"Target product: {cleaned_name} (extract only this product's price and stock; ignore unrelated products)."
        )
    if last_price is not None:
        sections.append(f"Previously seen price: {last_price:.2f} (context only; report what the page shows now).")
    if page_text:
        sections.append(f"Relevant text from the page:\n{relevant_text(page_text)}")
    if custom_prompt and (custom := custom_prompt.replace("{context_section}", "").strip()):
        sections.append(f"Additional instructions:\n{custom.replace('{currency_hint}', currency)}")
    return "\n\n".join(sections)


def parse_response(text: str) -> Extraction:
    data = json_repair.loads(text)
    if isinstance(data, list):
        data = next((entry for entry in data if isinstance(entry, dict)), None)
    if not isinstance(data, dict):
        raise ExtractionError(f"Model did not return JSON: {text[:200]!r}")
    try:
        return Extraction.model_validate(data)
    except ValidationError as exc:
        raise ExtractionError(f"Model returned invalid values: {data}") from exc


def parse_crop_box(value: str | None) -> tuple[float, float, float, float] | None:
    if not value:
        return None
    parts = [p.strip() for p in value.split(",")]
    if len(parts) != 4:
        return None
    try:
        x, y, w, h = (float(p) for p in parts)
    except ValueError:
        return None
    if not (0 <= x < 1 and 0 <= y < 1 and w > 0 and h > 0):
        return None
    return (x, y, min(w, 1.0 - x), min(h, 1.0 - y))


def _encode_image(raw_image: bytes, crop_box: tuple[float, float, float, float] | None = None) -> str:
    with Image.open(io.BytesIO(raw_image)) as opened:
        img = opened
        if crop_box is not None:
            x, y, w, h = crop_box
            width, height = opened.size
            left, top = max(0, int(x * width)), max(0, int(y * height))
            right, bottom = min(width, int((x + w) * width)), min(height, int((y + h) * height))
            if right > left and bottom > top:
                img = opened.crop((left, top, right, bottom))
        img.thumbnail((MAX_IMAGE_SIZE, MAX_IMAGE_SIZE), Image.Resampling.BILINEAR)
        buffer = io.BytesIO()
        img.convert("RGB").save(buffer, format="JPEG", quality=85)
    return base64.b64encode(buffer.getvalue()).decode()


def estimate_cost_usd(provider: str, model: str, prompt_tokens: int, completion_tokens: int) -> float:
    if provider == "ollama" or (prompt_tokens == 0 and completion_tokens == 0):
        return 0.0
    lowered = model.lower().split("/")[-1]
    for prefix, (in_rate, out_rate) in MODEL_PRICING_PER_M:
        if prefix in lowered:
            return round((prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000, 6)
    return 0.0


def _strict_json_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {k: {"type": [t, "null"] if nullable else t} for k, (t, nullable) in _EXTRACTION_FIELDS.items()},
        "required": list(_EXTRACTION_FIELDS),
    }


def _gemini_json_schema() -> dict[str, Any]:
    return {
        "type": "OBJECT",
        "properties": {
            k: {"type": t.upper(), **({"nullable": True} if nullable else {})}
            for k, (t, nullable) in _EXTRACTION_FIELDS.items()
        },
        "required": list(_EXTRACTION_FIELDS),
    }


def _resolve_api_key(provider: str, settings: AppSettings) -> str:
    if settings.ai_api_key:
        return settings.ai_api_key
    env_names = {
        "openai": ("OPENAI_API_KEY",),
        "anthropic": ("ANTHROPIC_API_KEY",),
        "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        "openrouter": ("OPENROUTER_API_KEY",),
    }.get(provider, ())
    return next((val for name in env_names if (val := os.getenv(name, "").strip())), "")


def _thinking_params(provider: str, model: str, settings: AppSettings) -> dict[str, Any]:
    if settings.ai_thinking:
        budget = THINKING_BUDGETS[settings.ai_reasoning_effort]
        max_tokens = settings.ai_max_tokens + budget
        return {
            "ollama": {"think": True, "max_tokens": max_tokens},
            "openai": {"reasoning_effort": settings.ai_reasoning_effort, "max_tokens": max_tokens},
            "anthropic": {
                "thinking": {"type": "enabled", "budget_tokens": budget},
                "max_tokens": max_tokens,
                "temperature": 1,
            },
            "gemini": {"thinking_budget": budget, "max_tokens": max_tokens},
            "openrouter": {"reasoning": {"effort": settings.ai_reasoning_effort}, "max_tokens": max_tokens},
        }.get(provider, {"max_tokens": max_tokens})

    if provider == "ollama":
        return {"think": False}
    if provider == "gemini":
        return {"thinking_budget": 0}
    if provider == "openai":
        bare = model.lower().split("/")[-1]
        if bare.startswith(("gpt-5.1", "gpt-5.2", "gpt-5.4")):
            return {"reasoning_effort": "none"}
        if bare.startswith(("gpt-5", "o1", "o3", "o4")):
            return {"reasoning_effort": "minimal"}
    return {}


async def _post_with_retries(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str],
    json_body: dict[str, Any],
    timeout: float,
    max_retries: int = 2,
) -> httpx.Response:
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            response = await client.post(url, headers=headers, json=json_body, timeout=timeout)
        except (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError) as exc:
            last_exc = exc
            if attempt < max_retries:
                await asyncio.sleep(0.5 * (2**attempt))
                continue
            raise ExtractionError(f"Request failed: {exc}") from exc

        if response.status_code in {429, 500, 502, 503, 504} and attempt < max_retries:
            await asyncio.sleep(0.5 * (2**attempt))
            continue
        if response.status_code >= 400:
            snippet = response.text.strip().replace("\n", " ")[:240]
            raise ExtractionError(f"HTTP {response.status_code} from model provider: {snippet}")
        return response

    raise ExtractionError(f"Request failed after retries: {last_exc}")


async def _call_openai_compat(client: httpx.AsyncClient, req: _CallReq) -> AIResponse:
    endpoint = req.base_url.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint = f"{endpoint}/chat/completions"

    payload: dict[str, Any] = {
        "model": req.model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": req.prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{req.image_b64}"}},
                ],
            }
        ],
        "max_tokens": req.thinking.get("max_tokens", req.settings.ai_max_tokens),
        "temperature": req.settings.ai_temperature,
    }
    for key in ("reasoning_effort", "reasoning"):
        if key in req.thinking:
            payload[key] = req.thinking[key]
    if req.json_mode:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "extraction", "strict": True, "schema": _strict_json_schema()},
        }

    headers = {"Content-Type": "application/json"}
    if req.api_key:
        headers["Authorization"] = f"Bearer {req.api_key}"
    if req.provider == "openrouter":
        headers.setdefault("X-Title", "Pricecious")

    data = (
        await _post_with_retries(
            client, endpoint, headers=headers, json_body=payload, timeout=float(req.settings.ai_timeout)
        )
    ).json()
    choice = (data.get("choices") or [{}])[0]
    content = (choice.get("message") or {}).get("content") or ""
    usage_raw = data.get("usage") or {}
    in_tok, out_tok = int(usage_raw.get("prompt_tokens") or 0), int(usage_raw.get("completion_tokens") or 0)
    return AIResponse(
        content=content,
        usage=AIUsage(in_tok, out_tok, estimate_cost_usd(req.provider, req.model, in_tok, out_tok)),
        finish_reason=choice.get("finish_reason"),
    )


async def _call_ollama(client: httpx.AsyncClient, req: _CallReq) -> AIResponse:
    endpoint = f"{req.base_url.rstrip('/')}/api/chat"
    payload: dict[str, Any] = {
        "model": req.model.removeprefix("ollama/"),
        "messages": [{"role": "user", "content": req.prompt, "images": [req.image_b64]}],
        "stream": False,
        "options": {
            "temperature": req.settings.ai_temperature,
            "num_predict": req.thinking.get("max_tokens", req.settings.ai_max_tokens),
        },
    }
    if "think" in req.thinking:
        payload["think"] = req.thinking["think"]
    if req.json_mode:
        payload["format"] = _strict_json_schema()

    timeout = float(req.settings.ai_timeout)
    headers = {"Content-Type": "application/json"}
    try:
        response = await _post_with_retries(client, endpoint, headers=headers, json_body=payload, timeout=timeout)
    except ExtractionError as exc:
        if req.json_mode and "HTTP 400" in str(exc):
            payload["format"] = "json"
            response = await _post_with_retries(client, endpoint, headers=headers, json_body=payload, timeout=timeout)
        else:
            raise

    data = response.json()
    return AIResponse(
        content=(data.get("message") or {}).get("content") or "",
        usage=AIUsage(int(data.get("prompt_eval_count") or 0), int(data.get("eval_count") or 0), 0.0),
        finish_reason=data.get("done_reason"),
    )


async def _call_anthropic(client: httpx.AsyncClient, req: _CallReq) -> AIResponse:
    endpoint = req.base_url.rstrip("/")
    if not endpoint.endswith("/v1/messages"):
        endpoint = f"{endpoint}/v1/messages"

    payload: dict[str, Any] = {
        "model": req.model,
        "max_tokens": req.thinking.get("max_tokens", req.settings.ai_max_tokens),
        "temperature": req.thinking.get("temperature", req.settings.ai_temperature),
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": req.image_b64}},
                    {"type": "text", "text": req.prompt},
                ],
            }
        ],
    }
    if "thinking" in req.thinking:
        payload["thinking"] = req.thinking["thinking"]
    if req.json_mode and not req.settings.ai_thinking:
        payload["tools"] = [
            {
                "name": "extract_price",
                "description": "Record extracted product price and stock information.",
                "input_schema": _strict_json_schema(),
            }
        ]
        payload["tool_choice"] = {"type": "tool", "name": "extract_price"}

    headers = {"Content-Type": "application/json", "x-api-key": req.api_key, "anthropic-version": ANTHROPIC_VERSION}
    data = (
        await _post_with_retries(
            client, endpoint, headers=headers, json_body=payload, timeout=float(req.settings.ai_timeout)
        )
    ).json()
    blocks = data.get("content") or []
    content = next(
        (json.dumps(b["input"]) for b in blocks if b.get("type") == "tool_use" and isinstance(b.get("input"), dict)), ""
    )
    if not content:
        content = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")

    usage_raw = data.get("usage") or {}
    in_tok, out_tok = int(usage_raw.get("input_tokens") or 0), int(usage_raw.get("output_tokens") or 0)
    stop_reason = data.get("stop_reason")
    return AIResponse(
        content=content,
        usage=AIUsage(in_tok, out_tok, estimate_cost_usd("anthropic", req.model, in_tok, out_tok)),
        finish_reason="length" if stop_reason == "max_tokens" else stop_reason,
    )


async def _call_gemini(client: httpx.AsyncClient, req: _CallReq) -> AIResponse:
    endpoint = f"{req.base_url.rstrip('/')}/v1beta/models/{req.model.removeprefix('gemini/')}:generateContent"
    gen_config: dict[str, Any] = {
        "temperature": req.settings.ai_temperature,
        "maxOutputTokens": req.thinking.get("max_tokens", req.settings.ai_max_tokens),
    }
    if "thinking_budget" in req.thinking:
        gen_config["thinkingConfig"] = {"thinkingBudget": req.thinking["thinking_budget"]}
    if req.json_mode:
        gen_config |= {"responseMimeType": "application/json", "responseSchema": _gemini_json_schema()}

    payload = {
        "contents": [
            {"parts": [{"text": req.prompt}, {"inline_data": {"mime_type": "image/jpeg", "data": req.image_b64}}]}
        ],
        "generationConfig": gen_config,
    }
    headers = {"Content-Type": "application/json", "x-goog-api-key": req.api_key}
    data = (
        await _post_with_retries(
            client, endpoint, headers=headers, json_body=payload, timeout=float(req.settings.ai_timeout)
        )
    ).json()
    candidate = (data.get("candidates") or [{}])[0]
    parts = (candidate.get("content") or {}).get("parts") or []
    content = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    usage_raw = data.get("usageMetadata") or {}
    in_tok = int(usage_raw.get("promptTokenCount") or 0)
    out_tok = int(usage_raw.get("candidatesTokenCount") or 0) + int(usage_raw.get("thoughtsTokenCount") or 0)
    raw_reason = candidate.get("finishReason")
    return AIResponse(
        content=content,
        usage=AIUsage(in_tok, out_tok, estimate_cost_usd("gemini", req.model, in_tok, out_tok)),
        finish_reason="length" if raw_reason == "MAX_TOKENS" else raw_reason,
    )


_PROVIDERS: dict[str, tuple[str, Callable[[httpx.AsyncClient, _CallReq], Awaitable[AIResponse]]]] = {
    "ollama": (OLLAMA_DEFAULT_BASE, _call_ollama),
    "anthropic": (ANTHROPIC_DEFAULT_BASE, _call_anthropic),
    "gemini": (GEMINI_DEFAULT_BASE, _call_gemini),
    "openai": (OPENAI_DEFAULT_BASE, _call_openai_compat),
    "openrouter": (OPENROUTER_DEFAULT_BASE, _call_openai_compat),
}


async def _call_model(prompt: str, image_b64: str, settings: AppSettings, json_mode: bool = True) -> AIResponse:
    provider = settings.ai_provider
    if provider not in _PROVIDERS:
        raise ExtractionError(f"Unsupported AI provider: {provider}")
    default_base, handler = _PROVIDERS[provider]
    thinking = _thinking_params(provider, settings.ai_model, settings)
    req = _CallReq(
        provider=provider,
        base_url=settings.ai_api_base or default_base,
        api_key=_resolve_api_key(provider, settings),
        model=settings.ai_model,
        prompt=prompt,
        image_b64=image_b64,
        settings=settings,
        thinking=thinking,
        json_mode=json_mode,
    )
    result = await handler(await _get_client(), req)
    limit = int(thinking.get("max_tokens", settings.ai_max_tokens))
    out_of_tokens = result.finish_reason == "length" or result.usage.completion_tokens >= limit
    if not result.content.strip() and out_of_tokens:
        advice = "turn Thinking off" if settings.ai_thinking else "pick a model that doesn't think first"
        raise ExtractionError(
            f"{settings.ai_model} used all {limit} tokens without answering, probably thinking. "
            f"Raise Max output tokens or {advice}."
        )
    return result


async def ask_detailed(
    screenshot: bytes,
    settings: AppSettings,
    *,
    url: str,
    page_text: str | None = None,
    custom_prompt: str | None = None,
    last_price: float | None = None,
    item_name: str | None = None,
    crop_box: tuple[float, float, float, float] | None = None,
) -> AIResponse:
    """Send the screenshot and prompt to the model and return reply content plus token/cost usage."""
    image = await asyncio.to_thread(_encode_image, screenshot, crop_box)
    prompt = build_prompt(url, page_text, custom_prompt, last_price, item_name=item_name)
    response = await _call_model(prompt, image, settings, json_mode=True)
    if not response.content.strip():
        logger.warning("%s returned an empty response in JSON mode; retrying without it", settings.ai_model)
        first_usage = response.usage
        retry = await _call_model(prompt, image, settings, json_mode=False)
        retry.usage = AIUsage(
            first_usage.prompt_tokens + retry.usage.prompt_tokens,
            first_usage.completion_tokens + retry.usage.completion_tokens,
            round(first_usage.cost_usd + retry.usage.cost_usd, 6),
        )
        response = retry
    if not response.content.strip():
        raise ExtractionError(f"{settings.ai_model} returned an empty response")
    logger.debug("Model response: %s", response.content)
    return response


async def ask(
    screenshot: bytes,
    settings: AppSettings,
    *,
    url: str,
    page_text: str | None = None,
    custom_prompt: str | None = None,
    last_price: float | None = None,
    item_name: str | None = None,
    crop_box: tuple[float, float, float, float] | None = None,
) -> str:
    """Send the screenshot and prompt to the model and return its raw reply."""
    return (
        await ask_detailed(
            screenshot,
            settings,
            url=url,
            page_text=page_text,
            custom_prompt=custom_prompt,
            last_price=last_price,
            item_name=item_name,
            crop_box=crop_box,
        )
    ).content


async def extract_detailed(screenshot: bytes, settings: AppSettings, **context) -> tuple[Extraction, AIUsage]:
    response = await ask_detailed(screenshot, settings, **context)
    return parse_response(response.content), response.usage


async def extract(screenshot: bytes, settings: AppSettings, **context) -> Extraction:
    return parse_response(await ask(screenshot, settings, **context))
