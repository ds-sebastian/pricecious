from unittest.mock import AsyncMock, MagicMock

import httpx

from app import extract_http


def test_parse_jsonld_product_and_graph():
    html = (
        """
    <html><head><title>Widget Pro | Store</title>
    <script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@graph": [
        {"@type": "WebPage"},
        {
          "@type": "Product",
          "name": "Widget Pro",
          "offers": {
            "@type": "Offer",
            "price": "199.99",
            "priceCurrency": "EUR",
            "availability": "https://schema.org/InStock",
            "priceSpecification": [{"price": "249.99", "priceType": "https://schema.org/ListPrice"}]
          }
        }
      ]
    }
    </script></head><body><p>Widget Pro in stock now. """
        + ("word " * 120)
        + """</p></body></html>
    """
    )
    cap = extract_http.parse_structured_html(html, url="https://store.example/p")
    assert cap is not None
    assert cap.method == "json_ld"
    assert cap.extraction is not None
    assert cap.extraction.price == 199.99
    assert cap.extraction.regular_price == 249.99
    assert cap.extraction.currency == "EUR"
    assert cap.extraction.in_stock is True


def test_parse_jsonld_aggregate_offer_range_and_out_of_stock():
    html = (
        """
    <html><head>
    <script type="application/ld+json">
    {
      "@type": "Product",
      "offers": {
        "@type": "AggregateOffer",
        "lowPrice": 129,
        "highPrice": 249,
        "priceCurrency": "USD",
        "availability": "http://schema.org/OutOfStock"
      }
    }
    </script></head><body>"""
        + ("text " * 120)
        + """</body></html>
    """
    )
    cap = extract_http.parse_structured_html(html, url="https://store.example/p")
    assert cap is not None and cap.extraction is not None
    assert (cap.extraction.price, cap.extraction.price_high, cap.extraction.in_stock) == (129.0, 249.0, False)


def test_parse_opengraph_microdata_and_selector_fallbacks():
    og_html = (
        '<html><head><meta property="product:price:amount" content="49.50">'
        '<meta property="product:price:currency" content="GBP">'
        '<meta property="product:availability" content="instock"></head>'
        "<body>" + ("word " * 120) + "</body></html>"
    )
    og_cap = extract_http.parse_structured_html(og_html, url="https://shop.co.uk/p")
    assert og_cap and og_cap.method == "opengraph"
    assert og_cap.extraction and (og_cap.extraction.price, og_cap.extraction.currency, og_cap.extraction.in_stock) == (
        49.5,
        "GBP",
        True,
    )

    micro_html = (
        '<html><body><span itemprop="price" content="79.00">$79</span>'
        '<span itemprop="priceCurrency" content="CAD"></span>'
        '<link itemprop="availability" href="https://schema.org/SoldOut" />' + ("word " * 120) + "</body></html>"
    )
    micro_cap = extract_http.parse_structured_html(micro_html, url="https://shop.ca/p")
    assert micro_cap and micro_cap.method == "microdata"
    assert micro_cap.extraction and micro_cap.extraction.price == 79.0 and micro_cap.extraction.in_stock is False

    sel_html = (
        '<html><body><div class="our-price">$321.00</div><button>Add to Cart</button>'
        + ("word " * 120)
        + "</body></html>"
    )
    sel_cap = extract_http.parse_structured_html(sel_html, url="https://shop.com/p", selector=".our-price")
    assert sel_cap and sel_cap.method == "selector"
    assert sel_cap.extraction and sel_cap.extraction.price == 321.0 and sel_cap.extraction.in_stock is True


def test_blocked_page_returns_none():
    html = (
        '<html><head><meta property="og:price:amount" content="10"></head>'
        "<body>Please verify you are a human captcha</body></html>"
    )
    assert extract_http.parse_structured_html(html, url="https://shop.com/p") is None


async def test_fetch_structured_handles_304_and_blocks_private_redirect(monkeypatch):
    resp_304 = MagicMock(spec=httpx.Response)
    resp_304.status_code = 304
    resp_304.headers = {"etag": '"v2"'}

    resp_redir = MagicMock(spec=httpx.Response)
    resp_redir.status_code = 302
    resp_redir.headers = {"location": "http://127.0.0.1/secret"}

    client = MagicMock(spec=httpx.AsyncClient)
    client.get = AsyncMock(side_effect=[resp_304, resp_redir])
    monkeypatch.setattr(extract_http, "_get_client", AsyncMock(return_value=client))

    res = await extract_http.fetch_structured("https://example.com/p", etag='"v1"')
    assert res is not None and res.not_modified is True and res.etag == '"v2"'

    blocked = await extract_http.fetch_structured("https://example.com/p")
    assert blocked is None
