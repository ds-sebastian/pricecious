<p align="center">
  <img src="frontend/public/logo.png" alt="Pricecious logo" width="80">
</p>

<h1 align="center">(My) Pricecious</h1>

<p align="center">
  Fast, slim self-hosted price tracker with HTTP structured extraction, direct CDP rendering, and Vision AI
</p>

> [!WARNING]
> This is 100% vibe-coded.

**Pricecious** tracks product prices and stock across stores. Each scheduled check first attempts a fast **HTTP structured-data pass** (`JSON-LD`, OpenGraph, Microdata, or CSS selectors with conditional `ETag`/`Last-Modified` requests). When a page requires JavaScript rendering or visual reading, Pricecious connects directly to Chrome DevTools Protocol (Browserless) over WebSockets, captures compressed WebP screenshots (optionally focused via an interactive `crop_box`), and queries your choice of Vision AI provider (**Ollama**, **OpenAI**, **Anthropic**, **Gemini**, or **OpenRouter**) via lightweight direct HTTP adapters. It stores full history, plots interactive **uPlot** charts, computes built-in damped-trend price forecasts and sale insights, normalizes multi-currency comparisons via live FX rates, and notifies you through [Apprise](https://github.com/caronc/apprise).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/items-dark.png">
  <img alt="Tracked Items page with product cards showing prices, sparklines, extraction badges, stock status, and targets" src="docs/screenshots/items-light.png">
</picture>

## Quick start (zero-DB SQLite default)

You need Docker, plus either a hosted Vision API key or a local Ollama vision model (e.g. `gemma3:4b`). Pricecious runs out of the box on SQLite in WAL mode — no external database container is required unless you prefer PostgreSQL.

1. Save this as `docker-compose.yml`:

    ```yaml
    services:
      app:
        image: ghcr.io/ds-sebastian/pricecious:latest
        container_name: pricecious-app
        ports:
          - "127.0.0.1:8000:8000"
        environment:
          - DATABASE_URL=sqlite+aiosqlite:///data/pricecious.db
          - BROWSERLESS_URL=ws://browserless:3000
          # Optional built-in auth and secret encryption key:
          # - PRICECIOUS_SECRET_KEY=change-me-to-a-long-random-string
          # - PRICECIOUS_AUTH_PASSWORD=change-me
        depends_on:
          - browserless
        extra_hosts:
          - "host.docker.internal:host-gateway"
        volumes:
          - pricecious_data:/app/data
          - screenshots_data:/app/screenshots

      browserless:
        image: browserless/chrome:latest
        expose:
          - "3000"
        environment:
          - MAX_CONCURRENT_SESSIONS=10

    volumes:
      pricecious_data:
      screenshots_data:
    ```

    To use PostgreSQL instead, set `DATABASE_URL=postgresql://user:password@db:5432/pricewatch` (the `asyncpg` driver is wired automatically).

2. Run `docker compose up -d` and open `http://localhost:8000`.
3. In **Settings**, choose your AI provider and model, then add items from the **Items** page.

## Security & optional authentication

Pricecious supports built-in optional authentication alongside reverse-proxy protection:

- **Dashboard login (`PRICECIOUS_AUTH_PASSWORD`)**: enables a login gate and signed `HttpOnly` session cookies (`pricecious_session`).
- **Programmatic access (`PRICECIOUS_API_KEY`)**: accepts `X-API-Key: <key>` or `Authorization: Bearer <key>` on API requests.
- **Reverse-proxy SSO (`PRICECIOUS_TRUSTED_AUTH_HEADER`)**: trusts an authenticated user header injected by Authelia/Authentik/Caddy/Nginx (e.g. `Remote-User`).
- **Secret encryption (`PRICECIOUS_SECRET_KEY`)**: encrypts stored AI API keys and Apprise URLs at rest with Fernet.

Even with built-in auth enabled, keep port `8000` bound behind a reverse proxy or trusted LAN/VPN firewall whenever possible. When sharing a Docker network with a reverse proxy, replace `ports` with `expose: ["8000"]`:

```nginx
location / {
    allow 192.168.1.0/24; # Replace with your LAN subnet
    allow 100.64.0.0/10;  # Tailscale range; remove if unused
    deny all;
    proxy_pass http://pricecious-app:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;  # Recommended for /api/events SSE stream
}
```

## Using it

- **Items & Product Groups**: add any product URL with `auto`, `http`, `browser`, or `vision` extraction mode. Group listings from multiple stores under a **Product Group** to track cross-store lowest prices in a unified currency. Switch between Grid cards (with inline SVG sparklines, WebP thumbnails, and live SSE check progress) and compact Table view, filter by tags/stock/deals/errors, sort, or apply bulk actions (pause, resume, tag, assign profile/group, delete).
- **Web Share Target & PWA**: installable as a Progressive Web App (`manifest.webmanifest`) so sharing a product link from mobile opens the prefilled Add Item dialog directly.
- **Item detail**: interactive **uPlot** price history with zoom, lowest/highest markers, out-of-stock shading, damped-trend forecast intervals, and sale insights (`median_price`, `typical_sale_price`, cadence, 30-day drop odds). Click a screenshot to inspect or drag-select a normalized `crop_box` region for focused AI reads. Filter, bulk-edit, or inspect historical reading screenshots in the readings table.
- **Compare**: overlay items by **Tag** or **Product Group** on a single chart with carried-forward tooltips and automatic FX currency conversion (`/api/fx-rates`).
- **Settings, Backups & Feeds**: monitor Vision AI calls/tokens/cost per model, test AI settings live against any item, configure notification profiles (with cooldowns, error alerts, below-median triggers, and screenshot attachments), inspect the notification delivery log, export/import JSON or CSV backups (`/api/export`, `/api/import`), subscribe via the Atom feed (`/feed.xml`), or scrape Prometheus telemetry (`/metrics`).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/item-dark.png">
  <img alt="Item detail page with uPlot price history chart, out-of-stock shading, damped-trend forecast, and sale insights" src="docs/screenshots/item-light.png">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/compare-dark.png">
  <img alt="Compare Stores page charting multiple items with automatic FX currency conversion and store ranking" src="docs/screenshots/compare-light.png">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/settings-dark.png">
  <img alt="Settings page showing Vision AI model configuration, usage telemetry, and notification profiles" src="docs/screenshots/settings-light.png">
</picture>

### When the AI gets it wrong

Use **Test AI** in Settings → Vision AI Model & Usage to run your draft settings against any item and inspect the extracted JSON and latency.

- Drag a **price region (`crop_box`)** on the item screenshot dialog so Vision AI only sees the price/stock area.
- Set a **Custom AI prompt** (`custom_prompt`), a **CSS selector**, or turn on **Include page text context for AI** in Settings.
- Raise **Min price confidence** or enable **Reject extreme price jumps** to filter outliers automatically.

### Extraction tiers & keeping AI costs down

1. **Tier 0 (`http`)**: fetches HTML directly (`httpx` + `selectolax`), respecting `ETag`/`Last-Modified` and extracting `JSON-LD`, OpenGraph, Microdata, or CSS selectors with zero browser or AI cost.
2. **Tier 1 (`browser`)**: renders via Browserless CDP (blocking trackers/fonts/media), reads in-page structured DOM data, and skips Vision AI whenever the page fingerprint is unchanged (`skip_unchanged_pages`).
3. **Tier 2 (`vision`)**: calls the configured multimodal Vision AI provider with native JSON Schema structured output and tracks token usage and USD cost per model.

Repeatedly failing items pause automatically after `max_consecutive_failures` (default `20`).

## Configuration

AI, scraper, validation, and schedule settings live in the **Settings** UI. Container startup options are read from environment variables:

| Variable | Description | Default |
| :--- | :--- | :--- |
| `DATABASE_URL` | SQLite (`sqlite+aiosqlite:///...`) or PostgreSQL (`postgresql://...`) connection string. | `sqlite+aiosqlite:///data/pricecious.db` |
| `BROWSERLESS_URL` | WebSocket URL of Browserless, or any Chrome with remote debugging. | `ws://browserless:3000` |
| `BROWSERLESS_TOKEN` | Browserless authentication token. | |
| `BROWSERLESS_BLOCK_ADS` | Enable Browserless ad blocking. | `false` |
| `BROWSERLESS_STEALTH` | Enable Browserless stealth flags. | `false` |
| `BROWSERLESS_HEADLESS` | Browserless headless mode query parameter (e.g. `new`). | |
| `BROWSERLESS_VIEWPORT_WIDTH` / `_HEIGHT` | Browser viewport dimensions in pixels. | |
| `SCREENSHOT_DIR` | Directory for WebP screenshots, thumbnails, and historical snapshots. | `screenshots` |
| `STATIC_DIR` | Directory containing built frontend static assets served at `/`. | `static` |
| `CORS_ORIGINS` | Extra trusted browser origins, comma separated. | |
| `PRICECIOUS_PUBLIC_URL` | Public base URL used for Atom feed and notification links (alias `PUBLIC_URL`). | |
| `PRICECIOUS_SECRET_KEY` | Secret key used for Fernet encryption and session signing (alias `SECRET_KEY`). | |
| `PRICECIOUS_AUTH_PASSWORD` | Enable password login gate on dashboard/API (alias `AUTH_PASSWORD`). | |
| `PRICECIOUS_API_KEY` | Static API key accepted via `X-API-Key` or `Bearer` token (alias `AUTH_API_KEY`). | |
| `PRICECIOUS_TRUSTED_AUTH_HEADER` | Trusted SSO username header from reverse proxy (alias `AUTH_TRUSTED_AUTH_HEADER`). | |
| `MAX_CONCURRENT_CHECKS` | Maximum concurrent item checks (`1`–`50`). | `5` |
| `MAX_PER_DOMAIN_CHECKS` | Maximum concurrent checks per hostname (`1`–`20`). | `2` |
| `LOG_LEVEL` | Application log level. | `INFO` |
| `LOG_FORMAT` | Log format: `text` or `json`. | `text` |
| `SQL_ECHO` | Enable SQLAlchemy query logging. | `false` |

Provider API key environment variables (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` / `GOOGLE_API_KEY`, and `OPENROUTER_API_KEY`) are used as fallbacks when no API key is stored in Settings.

The scraper validates resolved IPs to block private, loopback, link-local, and metadata addresses across redirects and WebSockets. Still run Browserless behind an egress firewall blocking internal addresses.

### Endpoints

- `GET /health` — database health status
- `GET /api/events` — Server-Sent Events live check-stage and update stream
- `GET /api/fx-rates` — cached daily USD exchange rates for multi-currency comparison
- `GET /api/export?format=json|csv` & `POST /api/import` — portable backup and restore
- `GET /feed.xml` — Atom syndication feed of price drops, deals, and stock changes
- `GET /metrics` — Prometheus text exposition metrics

### Notifications

Create profiles in **Settings** using any [Apprise URL](https://github.com/caronc/apprise/wiki) (`discord://...`, `ntfys://...`, `tgram://...`). Profiles support drops, target prices, new lows, below-median percentages, restock/out-of-stock transitions, error alerts, per-item cooldowns, optional screenshot attachments, and a persistent delivery log.

## Development

```bash
uv sync                                        # Python >= 3.12 toolchain + dev tools
uv run ruff check . && uv run ruff format .    # lint and format backend
uv run ty check app/                           # static type check backend
uv run pytest                                  # backend test suite (SQLite)

cd frontend
npm install                                    # TypeScript, React, uPlot, Vitest, Biome
npm run gen:api                                # regenerate src/api/schema.d.ts from FastAPI OpenAPI
npx biome ci .                                 # Biome lint + format check (npm run fix to auto-fix)
npm run typecheck                              # TypeScript strict type check
npm run test                                   # Vitest frontend unit/component suite
npm run build                                  # production bundle into dist/
npm run dev                                    # Vite dev server on :5173 (proxies to :8000)
```

Run the backend locally:

```bash
uv run alembic upgrade head
uv run granian --interface asgi app.main:app
```

Set `TEST_POSTGRES_URL` to also run migration verification against PostgreSQL.

## License

GNU General Public License v3.0; see [LICENSE](LICENSE).
