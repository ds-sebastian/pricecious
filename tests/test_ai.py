import io
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from PIL import Image

from app import ai
from app.ai import (
    Extraction,
    ExtractionError,
    build_prompt,
    infer_currency,
    parse_crop_box,
    parse_price,
    parse_response,
)
from app.settings import AppSettings


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$1,234.56", 1234.56),
        ("1.234,56 €", 1234.56),
        ("12,99", 12.99),
        ("1,234", 1234.0),
        ("1.234.567", 1234567.0),
        ("£ 49", 49.0),
        (".99", 0.99),
        ("free", None),
        ("", None),
    ],
)
def test_parse_price(text, expected):
    assert parse_price(text) == expected


def test_extraction_normalizes_model_output():
    extraction = Extraction.model_validate(
        {"price": "$1,299.00", "in_stock": "Out of Stock", "price_confidence": 1.7, "in_stock_confidence": None}
    )
    assert extraction.price == 1299.0
    assert extraction.in_stock is False
    assert extraction.price_confidence == 1.0
    assert extraction.in_stock_confidence == 0.0
    assert Extraction(in_stock="maybe").in_stock is None
    assert Extraction(currency=" eur ").currency == "EUR"
    assert Extraction(currency="€").currency is None


@pytest.mark.parametrize(
    "text",
    [
        '```json\n{"price": 19.99, "in_stock": true, "price_confidence": 0.9}\n```',
        'Sure! {"price": 19.99, "in_stock": true, "price_confidence": 0.9,}',
        '[{"price": 19.99, "in_stock": true, "price_confidence": 0.9}]',
    ],
)
def test_parse_response_repairs_common_mistakes(text):
    extraction = parse_response(text)
    assert (extraction.price, extraction.in_stock, extraction.price_confidence) == (19.99, True, 0.9)


@pytest.mark.parametrize("text", ["no json here", "[1, 2]", '{"price_confidence": "very"}'])
def test_parse_response_rejects_garbage(text):
    with pytest.raises(ExtractionError):
        parse_response(text)


@pytest.mark.parametrize(
    ("url", "currency"),
    [
        ("https://www.amazon.co.uk/dp/1", "GBP"),
        ("https://shop.de/x", "EUR"),
        ("https://www.amazon.com.au/x", "AUD"),
        ("https://store.co.jp/x", "JPY"),
        ("https://example.com/x", "USD"),
        ("https://uk.example.com/x", "USD"),
        ("not a url", "USD"),
    ],
)
def test_infer_currency(url, currency):
    assert infer_currency(url) == currency


def test_prompt_includes_context_and_appends_custom_instructions():
    prompt = build_prompt(
        "https://shop.de/item",
        page_text="Header " * 400 + "Price: 19,99 € In Stock " + "Footer " * 400,
        custom_prompt="Ignore the refurbished price. {context_section}",
        last_price=21.5,
    )
    assert '"currency": "EUR"' in prompt
    assert "Previously seen price: 21.50" in prompt
    assert "19,99 € In Stock" in prompt
    assert len(prompt) < 3500
    assert prompt.endswith("Additional instructions:\nIgnore the refurbished price.")
    assert "Respond ONLY with JSON" in prompt


def test_relevant_text_falls_back_to_start_of_page():
    assert ai.relevant_text("nothing useful here", limit=7) == "nothing"


def _mock_http(monkeypatch, responses: list[dict | tuple[int, dict]]):
    posted: list[tuple[str, dict, dict]] = []
    queue = list(responses)

    async def post(url, *, headers=None, json=None, timeout=None):
        posted.append((url, headers or {}, json or {}))
        item = queue.pop(0)
        status, body = item if isinstance(item, tuple) else (200, item)
        resp = MagicMock(spec=httpx.Response)
        resp.status_code = status
        resp.text = str(body)
        resp.json.return_value = body
        return resp

    client = MagicMock(spec=httpx.AsyncClient)
    client.post = AsyncMock(side_effect=post)
    monkeypatch.setattr(ai, "_get_client", AsyncMock(return_value=client))
    return posted


async def test_ollama_retries_without_json_mode_when_response_is_empty(monkeypatch, png):
    posted = _mock_http(
        monkeypatch,
        [
            {"message": {"content": ""}, "done_reason": "stop", "prompt_eval_count": 100, "eval_count": 5},
            {
                "message": {"content": '{"price": 5, "price_confidence": 0.8}'},
                "done_reason": "stop",
                "prompt_eval_count": 100,
                "eval_count": 12,
            },
        ],
    )

    extraction, usage = await ai.extract_detailed(png, AppSettings(), url="https://example.com")

    assert extraction.price == 5
    assert usage.prompt_tokens == 200
    assert usage.completion_tokens == 17
    assert usage.cost_usd == 0.0
    (url1, _, body1), (_, _, body2) = posted
    assert url1 == f"{ai.OLLAMA_DEFAULT_BASE}/api/chat"
    assert isinstance(body1["format"], dict) and "format" not in body2
    assert body1["model"] == "gemma3:4b"
    assert body1["think"] is False


@pytest.mark.parametrize(
    "payload",
    [
        {"message": {"content": ""}, "done_reason": "stop", "eval_count": 1000},
        {"message": {"content": ""}, "done_reason": "length", "eval_count": 0},
    ],
)
async def test_a_reply_that_ran_out_of_tokens_is_not_retried(monkeypatch, png, payload):
    posted = _mock_http(monkeypatch, [payload])

    with pytest.raises(ExtractionError, match=r"used all 1000 tokens without answering.*doesn't think first"):
        await ai.extract(png, AppSettings(), url="https://example.com")
    assert len(posted) == 1


async def test_extract_fails_when_model_stays_silent(monkeypatch, png):
    _mock_http(
        monkeypatch,
        [
            {"message": {"content": ""}, "done_reason": "stop", "eval_count": 0},
            {"message": {"content": ""}, "done_reason": "stop", "eval_count": 0},
        ],
    )
    with pytest.raises(ExtractionError, match="empty response"):
        await ai.extract(png, AppSettings(), url="https://example.com")


async def test_openai_uses_structured_output_and_env_key_fallback(monkeypatch, png):
    monkeypatch.setenv("OPENAI_API_KEY", "env-openai-key")
    posted = _mock_http(
        monkeypatch,
        [
            {
                "choices": [{"message": {"content": '{"price": 5}'}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 50},
            }
        ],
    )

    extraction, usage = await ai.extract_detailed(
        png, AppSettings(ai_provider="openai", ai_model="gpt-5-mini"), url="https://x.com"
    )

    assert extraction.price == 5
    assert usage.cost_usd > 0
    url, headers, body = posted[0]
    assert url == f"{ai.OPENAI_DEFAULT_BASE}/chat/completions"
    assert headers["Authorization"] == "Bearer env-openai-key"
    assert body["response_format"]["type"] == "json_schema"
    assert body["reasoning_effort"] == "minimal"


async def test_openrouter_adapter_sends_schema_and_headers(monkeypatch, png):
    posted = _mock_http(
        monkeypatch,
        [{"choices": [{"message": {"content": '{"price": 42}'}, "finish_reason": "stop"}]}],
    )
    await ai.extract(
        png,
        AppSettings(ai_provider="openrouter", ai_model="google/gemini-2.5-flash", ai_api_key="or-key"),
        url="https://x.com",
    )
    url, headers, body = posted[0]
    assert url == f"{ai.OPENROUTER_DEFAULT_BASE}/chat/completions"
    assert headers["Authorization"] == "Bearer or-key"
    assert body["response_format"]["type"] == "json_schema"


async def test_anthropic_uses_tool_choice_when_not_thinking_and_omits_when_thinking(monkeypatch, png):
    posted = _mock_http(
        monkeypatch,
        [
            {
                "content": [{"type": "tool_use", "name": "extract_price", "input": {"price": 77.5}}],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 500, "output_tokens": 40},
            },
            {
                "content": [{"type": "thinking", "thinking": "..."}, {"type": "text", "text": '{"price": 77.5}'}],
                "stop_reason": "end_turn",
                "usage": {"input_tokens": 500, "output_tokens": 200},
            },
        ],
    )

    res1 = await ai.extract(
        png,
        AppSettings(ai_provider="anthropic", ai_model="claude-haiku-4-5", ai_api_key="ant-key"),
        url="https://x.com",
    )
    assert res1.price == 77.5
    assert posted[0][2]["tool_choice"] == {"type": "tool", "name": "extract_price"}

    res2 = await ai.extract(
        png,
        AppSettings(ai_provider="anthropic", ai_model="claude-sonnet-4-5", ai_api_key="ant-key", ai_thinking=True),
        url="https://x.com",
    )
    assert res2.price == 77.5
    assert "tool_choice" not in posted[1][2]
    assert posted[1][2]["thinking"]["type"] == "enabled"
    assert posted[1][2]["temperature"] == 1


async def test_gemini_adapter_sends_response_schema_and_thinking_budget(monkeypatch, png):
    posted = _mock_http(
        monkeypatch,
        [
            {
                "candidates": [{"content": {"parts": [{"text": '{"price": 99.0}'}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 300, "candidatesTokenCount": 25},
            }
        ],
    )

    res = await ai.extract(
        png,
        AppSettings(ai_provider="gemini", ai_model="gemini-2.5-flash", ai_api_key="gem-key"),
        url="https://x.com",
    )
    assert res.price == 99.0
    url, headers, body = posted[0]
    assert "gemini-2.5-flash:generateContent" in url
    assert headers["x-goog-api-key"] == "gem-key"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}


@pytest.mark.parametrize(
    ("provider", "model", "thinking", "expected"),
    [
        ("ollama", "qwen3:4b", False, {"think": False}),
        ("ollama", "qwen3:4b", True, {"think": True, "max_tokens": 3048}),
        ("openai", "gpt-5-mini", False, {"reasoning_effort": "minimal"}),
        ("openai", "gpt-5.1", False, {"reasoning_effort": "none"}),
        ("openai", "gpt-4o", False, {}),
        ("openai", "gpt-5-mini", True, {"reasoning_effort": "medium", "max_tokens": 3048}),
        ("gemini", "gemini-2.5-flash", False, {"thinking_budget": 0}),
        ("anthropic", "claude-sonnet-4-5", False, {}),
        (
            "anthropic",
            "claude-sonnet-4-5",
            True,
            {"thinking": {"type": "enabled", "budget_tokens": 2048}, "max_tokens": 3048, "temperature": 1},
        ),
        ("openrouter", "qwen/qwen3-vl", False, {}),
    ],
)
def test_thinking_settings_map_to_each_provider(provider, model, thinking, expected):
    settings = AppSettings(ai_provider=provider, ai_thinking=thinking, ai_reasoning_effort="medium")
    assert ai._thinking_params(provider, model, settings) == expected


def test_crop_box_parses_and_crops_image():
    assert parse_crop_box("0.25,0.25,0.5,0.5") == (0.25, 0.25, 0.5, 0.5)
    assert parse_crop_box("bad") is None
    assert parse_crop_box("1.2,0,0.5,0.5") is None

    img = Image.new("RGB", (200, 100), "white")
    for x in range(50, 150):
        for y in range(25, 75):
            img.putpixel((x, y), (0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    encoded = ai._encode_image(buf.getvalue(), crop_box=(0.25, 0.25, 0.5, 0.5))
    import base64

    with Image.open(io.BytesIO(base64.b64decode(encoded))) as cropped:
        assert cropped.size == (100, 50)
        assert cropped.getpixel((50, 25))[0] < 30  # center is black


@pytest.mark.parametrize(
    ("price", "low", "high"),
    [
        ("$1,799 - $2,048", 1799.0, 2048.0),
        ("$1,799–$2,048", 1799.0, 2048.0),  # noqa: RUF001 - an en dash, as stores write ranges
        ("1.234,56 € to 1.499,00 €", 1234.56, 1499.0),
        ([2048, 1799], 1799.0, 2048.0),
        ("$129.99", 129.99, None),
        ("$1,799 - Limited Time", 1799.0, None),
    ],
)
def test_price_ranges_become_low_and_high(price, low, high):
    extraction = Extraction.model_validate({"price": price})
    assert (extraction.price, extraction.price_high) == (low, high)


def test_regular_price_and_promotion_are_sanity_checked():
    sale = Extraction.model_validate(
        {"price": "$1,799", "regular_price": "$1,899", "promotion": "  Limited   Time Offer "}
    )
    assert (sale.regular_price, sale.promotion) == (1899.0, "Limited Time Offer")

    not_a_sale = Extraction.model_validate({"price": 50, "regular_price": 45, "price_high": 40, "promotion": "null"})
    assert (not_a_sale.regular_price, not_a_sale.price_high, not_a_sale.promotion) == (None, None, None)


def test_prompt_covers_popups_ranges_and_promotions():
    prompt = build_prompt("https://example.com")
    for phrase in ("Ignore popups", "price_high", "regular_price", "promotion"):
        assert phrase in prompt


def test_prompt_includes_target_product_name_and_null_price_rule():
    prompt = build_prompt(
        "https://home.woot.com/offers/oxo",
        item_name="  OXO Good Grip   Shower Caddy ",
    )
    assert "Target product: OXO Good Grip Shower Caddy" in prompt
    assert "ignore unrelated products" in prompt
    assert "return null" in prompt
