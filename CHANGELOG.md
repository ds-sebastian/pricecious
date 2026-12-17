# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.1] - 2026-12-16

### Fixed
- Sold-out product pages that hide their own price (such as Woot offers) no longer auto-scroll down to bottom "Best sellers" / related-product carousels and extract an unrelated item's price. `smart_scroll_pixels` also no longer scrolls past a matched CSS selector or already-visible price/sold-out status.
- Browser-rendered DOM extraction now collects Schema.org `itemprop` microdata (`price`, `priceCurrency`, `availability`) alongside JSON-LD and OpenGraph tags.
- Vision extraction prompts now include the tracked product's name and explicitly instruct the model to ignore recommended/unrelated products and return `null` when the target product shows no price.
- Unexpected check crashes (such as screenshot write `PermissionError`s) now record a check failure (`check_failed`) with backoff instead of silently looping every minute with no UI error.
- Docker startup now pins the `pricecious` user to UID `100` / GID `101`, repairs ownership on `/app/data` and `/app/screenshots` for existing root-owned bind mounts (with optional `PUID`/`PGID` overrides), and drops privileges via `setpriv` before starting the app.

### Changed
- Dependencies upgraded to their latest compatible releases (FastAPI 0.167.0, ty 1.4.0, lucide-react 1.90.0, jsdom 31.2.0, `@testing-library/user-event`).

## [0.4.0] - 2026-12-10

### Added
- **Multi-tier extraction pipeline:** HTTP structured extraction (`httpx` + `selectolax` for `JSON-LD`, OpenGraph, Microdata, CSS selectors, and conditional `ETag`/`Last-Modified` requests) → direct Browserless Chrome DevTools Protocol rendering over WebSockets (`app/cdp.py`) → direct HTTP Vision AI adapters with native JSON Schema structured output (`app/ai.py`). Per-item `extraction_mode` (`auto`, `http`, `browser`, `vision`) and `last_extraction_method` tracking.
- **Zero-DB SQLite default:** Runs out of the box with `sqlite+aiosqlite:///data/pricecious.db` in WAL mode alongside full PostgreSQL (`asyncpg`) support.
- **Pure-Python forecasting & sale insights:** Built-in damped Holt linear-trend forecasting with weekly seasonality and `compute_sale_insights` (`median_price`, `typical_sale_price`, `sale_frequency_days`, `drop_probability_30d`) in `app/forecast.py`.
- **Product Groups & normalized tags:** Group multi-store listings for the same product (`products` table + UI) to track cross-store lowest prices in a unified currency, backed by normalized `tags` / `item_tags` tables.
- **Multi-currency live FX normalization:** Daily ECB/Frankfurter exchange rates (`app/fx.py`, `/api/fx-rates`) with automatic currency conversion on the Compare page.
- **Real-time & feed endpoints:** Server-Sent Events live check progress (`GET /api/events`), Atom syndication feed (`GET /feed.xml`), Prometheus exposition metrics (`GET /metrics`), and JSON/CSV backup & restore (`GET /api/export`, `POST /api/import`).
- **Interactive screenshots & visual cropping:** WebP screenshots and 480px thumbnails with drag-to-select normalized `crop_box` regions and lazy historical reading snapshots.
- **Notifications & delivery log:** Persistent `notification_logs`, per-profile cooldowns, below-median triggers, error alerts, default-profile selection, and optional screenshot attachments.
- **Optional authentication & PWA:** Dashboard login gate (`PRICECIOUS_AUTH_PASSWORD`), static API keys (`PRICECIOUS_API_KEY`), reverse-proxy SSO (`PRICECIOUS_TRUSTED_AUTH_HEADER`), Fernet at-rest encryption (`PRICECIOUS_SECRET_KEY`), and PWA Web Share Target (`manifest.webmanifest`).
- **TypeScript + uPlot + Vitest frontend:** Strict TypeScript frontend using React Query, route code-splitting (`React.lazy`), OpenAPI-generated schema types (`openapi-typescript`), interactive `uPlot` charts, and updated light/dark screenshots (including Settings).

### Changed
- **Slashed runtime, bundle & test overhead:** Replaced LiteLLM, Playwright (runtime dependency), Prophet, pandas, numpy, CmdStan, and Recharts with direct HTTP/WebSocket clients, pure-Python math, and `uPlot`. Parallelized CDP setup/screenshot capture, single-pass WebP encoding, batched notification cooldown queries, added settings caching, and optimized pytest + Vitest execution (`vitest` `vmThreads`, session-scoped async DB fixtures).
- **Dependencies & tooling updated to latest:** Python toolchain (`fastapi 0.166.0`, `starlette 1.10.0`, `sqlalchemy 2.1.10`, `apprise 2.4.0`, `granian 2.8.10`, `anyio 4.16.0`, `json-repair 0.64.10`, `pydantic-settings 2.16.4`), frontend toolchain (`vite 8.4.2`, `@tanstack/react-query 5.108.7`, `lucide-react 1.89.0`, `react 19.3.1`, `@biomejs/biome 2.6.10`, `uplot 1.6.32`, `vitest 5.1.2`), CI actions (`setup-uv@v10.4.2`, `cosign-installer@v4.1.4`, `setup-qemu-action@v4`), and pre-commit hooks (`v6.0.0`).

### Security
- SSRF protections validate resolved IPs across HTTP redirects and CDP WebSocket connections, plus cross-origin write protection middleware and signed `HttpOnly` session cookies.

## [0.3.3] - 2026-11-12

### Fixed
- Adding an item without a currency failed with "Request failed (500)". A blank or null currency is now detected from
  the store's domain, as intended. Saving an item with its currency cleared failed the same way.

### Changed
- Dependencies upgraded to their latest patch releases (LiteLLM 1.106.6, pydantic 2.14.3, SQLAlchemy 2.1.8,
  pandas 3.1.1, Vite 8.3.6, ...).

## [0.3.2] - 2026-10-24

### Security
- LiteLLM is now required to be 1.106.2 or newer and the compromised 1.107.0 release (published 2026-10-21 and since
  pulled from PyPI) is excluded. No previous Pricecious release ever shipped 1.107.0.
- The Docker image is built on the current Node.js 22 release, which includes the October 2026 Node.js security fixes.
- Dependabot now waits 3 days before proposing a new release, so a compromised version is usually pulled before it
  would be auto-merged. Security updates are not delayed.

### Changed
- Dependencies upgraded to their latest compatible versions (LiteLLM 1.106, FastAPI 0.162, Starlette 1.9, Pillow 13,
  pandas 3.1, Prophet 1.5, asyncpg 0.32, Apprise 2.0, Vite 8.3, ...).

## [0.3.1] - 2026-09-25

### Fixed
- Deleting an item or notification profile failed with "Request failed (403)" behind reverse proxies whose firewall
  only allows GET and POST (the OWASP Core Rule Set default, used by CrowdSec AppSec and ModSecurity setups). The web
  UI now sends edits and deletes as POST; the REST API is unchanged.
- A reading's stock can be set back to unknown.
- Editing or deleting readings now also updates the item's price and stock confidence.
- "Select all matching" readings no longer shrinks to one page when a row or page is unticked.
- Alerts show a price of 0 instead of leaving it out.
- Version bumps also update `uv.lock`, so the next release doesn't fail `uv sync --locked`.

### Changed
- Dependencies upgraded to their latest compatible versions (SQLAlchemy 2.1, Starlette 1.7, LiteLLM 1.102, ...).

## [0.3.0] - 2026-09-25

### Added
- **Change detection:** checks skip the AI while a page's prices and stock wording match the last AI check (at least
  one real AI check a day; "Check now" always uses it). On by default; Settings shows how many checks it saved.
- **Currencies:** each item keeps its currency, detected from the page on the first check (or the site's domain) and
  editable. Prices, charts and notifications use it instead of always showing `$`.
- **Test AI settings:** run the settings form, saved or not, on one of your items and see the model's answer.
- **Faster adding:** a bookmarklet adds the page you're on, and items added without a name take the page title.
- **Deals:** "Lowest price seen" and "Lowest in 90 days" badges, and an optional "new lowest price" notification
  that replaces the price-drop message when both apply. Misreads never count as a record.
- **Filters:** "Needs attention" and "Deals" views on the Items page.
- **History filters:** filter an item's readings by price range, stock (including unknown) and confidence, including
  "low", meaning below your minimum confidence, so those readings never changed the price.
- **Bulk history fixes:** tick readings, or every reading matching the filters across pages, then delete them or set
  the right price and stock in one go.
- **Check all cooldown:** "Check all" skips items checked in the last 5 minutes and says how many it skipped.
- **Price ranges and sales:** pages that list a range across options ("$1,799 – $2,048") record the cheapest option
  as the price and show the top of the range. The crossed-out "was" price and the store's promotion label ("Limited
  Time Offer") are recorded too, shown as a sale badge with the discount, and mentioned in alerts. Site-wide banners
  don't count as a promotion.
- **README screenshots** of the current UI in light and dark.

### Changed
- **Thinking:** "Reasoning effort" (OpenAI only) became **Thinking (if available)** for every provider, off by
  default, with a **Reasoning level** (low by default) used when it's on. Off uses the least thinking each model
  allows; on adds a thinking allowance on top of Max output tokens so the answer still fits. OpenAI users who had
  chosen a reasoning level keep thinking on at that level.
- **Popups:** signup and cookie popups are closed with their own close or "no thanks" buttons (never a sign-up
  button), and any overlay still covering the page is hidden before the screenshot. The AI is also told to read the
  product behind anything left over.
- **Change detection** also watches sale wording ("limited time", "% off", "clearance"), so a sale starting or
  ending on an unchanged price is still read.
- **Charts:** thinning long histories keeps each period's real first, last, lowest and highest readings instead of
  averaging them, which drew prices that never existed.
- **Rewrite:** Backend reorganized into a few flat modules and the frontend rebuilt with fewer dependencies (no Radix,
  axios, date-fns or APScheduler, slowapi, tenacity, cachetools).
- **UI:** Analytics and History merged into a page per item. Tag comparison moved to Compare. Settings are saved with
  one explicit Save instead of on every keystroke.
- **AI:** An item's custom prompt now adds instructions to the built-in prompt instead of replacing it.
- **Docker:** Images install the exact locked dependency versions.

### Fixed
- Temperature and confidence sliders in Settings did nothing.
- Editing the masked API key saved the mask plus whatever was typed.
- Choosing a non-Ollama provider kept sending requests to the Ollama base URL.
- The target-price alert repeated on every check while the price stayed below target.
- Manual and "check all" runs ignored the concurrency limit, and the scheduler skipped beats during long runs.
- Items stayed stuck "refreshing" for an hour after a restart.
- The price history index was dropped by an earlier migration, slowing charts and history.
- Paused items could not be resumed from the UI.
- Unknown stock was shown as "Out of stock" in history.
- `SCREENSHOT_DIR` was not the directory the UI served screenshots from.
- The app failed to start when Browserless was not reachable yet.
- Failed test notifications were reported as sent.
- Check failures now say why (bot check, load error, AI error) instead of a generic message.
- European prices such as `1.234,56` are parsed correctly.
- Thinking models (Qwen 3 in Ollama, Gemini 2.5 and others) could spend the whole token budget reasoning and return
  nothing, failing with "returned an empty response". Thinking is now off by default, and a reply that runs out of
  tokens before answering says so instead of being retried.
- Pages showing "unable to display the requested page" are reported as blocked instead of being sent to the AI.
- Correcting a low-confidence reading by hand left it ignored by deals and new-low alerts; corrected readings now
  count as confirmed.
- Trackers blocked by a DNS blocklist were logged as blocked requests on every check, and LiteLLM logged each AI call
  twice at INFO. Both are now quiet (set `LITELLM_LOG` to see LiteLLM's logs).

## [0.2.3] - 2026-03-01

### Added
- **Browserless:** Replaced `BROWSERLESS_LAUNCH_OPTS_BASE64` with individual, human-readable environment variables for easier configuration.
- **CI:** Added frontend Biome lint/format checks and Dependabot support for GitHub Actions dependencies.

### Changed
- **Dependencies:** Updated frontend dependencies — React 18 → 19, react-router-dom 6 → 7, @vitejs/plugin-react 4 → 5.

### Fixed
- **CI:** Simplified CI workflow, fixed linting issues, and added automated dependency update configuration.
- **Browserless:** Improved startup timeout handling for more reliable browser connections.

## [0.2.2] - 2025-12-16

### Added
- **Browserless:** Added standard Chromium support and improved connection error handling/URL discovery to support more browserless configurations.
- **Forecast:** Added "beta" label to forecast feature.

### Fixed
- **UI:** Removed redundant "next check" and "interval" display from ItemCard.
- **Tests:** Fixed ScraperService mocking and database engine disposal in tests.

## [0.2.1] - 2025-12-10

### Added
- **Scheduler:** Implemented scheduled data refresh job with configurable interval.
- **Robustness:** Added retry logic in `AIService` to handle empty LLM responses gracefully.
- **Tests:** Added integration tests for scheduler startup and job registration.

### Fixed
- **Scraper:** Enhanced scraper to exit early on navigation failures and reset browser state.
- **Hyperscaling:** Fixed heartbeat mechanism for `scheduled_refresh`.
- **AI:** Automatically infer Ollama provider from API base URL.
- **AI:** Enforced `json_repair` usage for more reliable JSON parsing.

### Refactor
- **Lifecycle:** Enhanced application lifespan management with robust error handling and graceful shutdown.

## [0.2.0] - 2025-12-07

### Added
- **Analytics:** Comprehensive Item Analytics page with price history charts, statistics, outlier filtering, and time window selection.
- **Forecasting:** Implemented Prophet model for price forecasting with dynamic seasonality, regressor configuration, and horizon capping.
- **Stock Tracking:** Track and visualize in-stock status (depleted/restocked) in analytics charts.
- **UI:** New Table UI component and Min/Max price annotations on charts.
- **AI:** Custom AI prompt field for items.
- **Server:** Switched to **Granian** as the web server for better performance.
- **Settings:** Comprehensive settings management page.
- **Development:** Integrated Biome for frontend formatting and Ruff updates.

### Changed
- **Database:** Major migration to **SQLAlchemy 2.0** async/await syntax.
- **Performance:** Implemented analytics data caching and SQL-based aggregation.
- **Performance:** Price history downsampling for large datasets.
- **Refactor:** Standardized datetime handling to UTC across the application.
- **Refactor:** Externalized database session management and improved scheduler thread safety.

### Fixed
- Fixed JSX issues in History page.
- Addressed outlier prevention bugs.
- Fixed asynchronous Alembic migrations by implementing async engine.

## [0.1.6] - 2025-11-27

### Added
- Calculate and display dynamic item refresh intervals and next check times.
- Display item refresh interval on card.

### Changed
- Clarify interval terminology in settings from 'check' to 'refresh'.
- Remove job next run display from settings.
- Ruff updates (linting/formatting fixes).

### Fixed
- Standardize datetime handling to use naive local times for database consistency.
- Add `next_check` and `interval` fields to `Watch` schema.
- Extract scraper initialization logic, update dependencies, and add a reconnection deadlock test.
- Remove UTC import and usage from datetime comparisons.
## [0.1.5] - 2025-11-25

### Added
- Shared Playwright browser instance in `ScraperService` for better resource management.
- Minimum check duration enforcement for item checks.

### Changed
- Refactored scheduler for thread-safe database sessions.
- Centralized database session management for item retrieval.
- Enhanced AI service API base configuration.
- Made item check interval nullable and updated interval determination logic.

### Fixed
- Improved scraper input validation.
- Enhanced Playwright browser connection robustness.

## [0.1.4] - 2025-11-23

### Added
- AI reasoning effort setting for controlling model reasoning depth.
- OpenRouter provider support for additional AI model access.
- Empty LLM response validation to catch and handle empty AI responses.

### Changed
- Refactored AI service configuration for better maintainability.
- Improved `ai_api_base` default handling in settings.
- Increased AI service's default max tokens for better output quality.
- Suppressed verbose litellm logging to reduce noise.
- Updated dependencies and reordered Alembic imports.

## [0.1.3] - 2025-11-23

### Fixed
- AI provider switching issues (specifically Ollama to OpenAI).
- Handling of unsupported parameters (e.g., `temperature`) for certain models.
- Improved error messages for provider/model configuration mismatches.

## [0.1.2] - 2025-11-22

### Fixed
- CI/CD configuration issues (Docker tagging, isort, Codecov).

## [0.1.1] - 2025-11-22

### Changed
- Version bump.

## [0.1.0] - 2025-11-22

### Added
- Initial release of Pricecious.
- Basic API structure with FastAPI.
- Database integration with SQLAlchemy and PostgreSQL.
- Docker support for containerized deployment.
- CI/CD pipeline with GitHub Actions.
