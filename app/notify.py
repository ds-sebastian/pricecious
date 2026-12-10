"""Alert generation, Apprise delivery with retries, cooldowns, and delivery log persistence."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlparse

import apprise
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import infer_currency
from app.database import utcnow
from app.models import Item, NotificationLog, Product
from app.security import decrypt_secret

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Alert:
    event_type: str
    title: str
    body: str


def mask(url: str) -> str:
    """Hide credentials but keep the service name visible, e.g. 'discord://********'."""
    plain = decrypt_secret(url) if url.startswith("enc:v1:") else url
    scheme, has_scheme, _ = plain.partition("://")
    return f"{scheme}://********" if has_scheme else "********"


def is_valid_url(url: str) -> bool:
    plain = decrypt_secret(url) if url.startswith("enc:v1:") else url
    return bool(apprise.Apprise().add(plain))


async def send(
    url: str,
    title: str,
    body: str,
    *,
    attach: str | None = None,
    retries: int = 2,
) -> bool:
    plain_url = decrypt_secret(url) if url.startswith("enc:v1:") else url

    def _deliver() -> bool:
        notifier = apprise.Apprise()
        if not notifier.add(plain_url):
            return False
        if attach and Path(attach).is_file():
            return bool(notifier.notify(title=title, body=body, attach=attach))
        return bool(notifier.notify(title=title, body=body))

    for attempt in range(retries + 1):
        try:
            sent = await asyncio.to_thread(_deliver)
        except Exception as exc:
            logger.warning("Notification attempt %d failed for %s: %s", attempt + 1, title, exc)
            sent = False
        if sent:
            return True
        if attempt < retries:
            await asyncio.sleep(0.5 * (attempt + 1))

    logger.warning("Notification failed after %d attempts: %s", retries + 1, title)
    return False


CURRENCY_SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "INR": "₹", "KRW": "₩"}


def money(value: float, currency: str) -> str:
    symbol = CURRENCY_SYMBOLS.get(currency)
    return f"{symbol}{value:,.2f}" if symbol else f"{value:,.2f} {currency}"


def display_name(item: Item) -> str:
    return item.name or urlparse(item.url or "").hostname or item.url or "Item"


def _append_links(body: str, item: Item, public_url: str = "") -> str:
    lines = [body]
    if item.url:
        lines.append(item.url)
    if public_url and item.id is not None:
        lines.append(f"{public_url.rstrip('/')}/items/{item.id}")
    return "\n".join(lines)


def build_alerts(
    item: Item,
    old_price: float | None,
    old_stock: bool | None,
    previous_low: float | None = None,
    *,
    median_90d: float | None = None,
    public_url: str = "",
) -> list[Alert]:
    """Return structured Alert entries for the changes the item's notification profile wants to hear about."""
    profile = item.notification_profile
    if profile is None:
        return []

    name = display_name(item)
    target = item.target_price
    price = item.current_price
    in_stock = item.in_stock
    currency = item.currency or infer_currency(item.url or "")

    found: list[Alert] = []
    dropped = price is not None and old_price is not None and price < old_price
    drop = (old_price - price) / old_price * 100 if dropped and old_price else 0.0
    cheapest = " for the cheapest option" if item.price_high else ""
    now = f"{money(price, currency)}{cheapest}" if price is not None else ""
    promo = f" ({item.promotion})" if item.promotion else ""
    change = f"Down {drop:.1f}% to {now} (was {money(old_price, currency)}){promo}" if dropped else ""

    if profile.notify_on_new_low and dropped and previous_low is not None and price < previous_low:
        found.append(
            Alert(
                "new_low",
                f"Lowest price yet: {name}",
                _append_links(f"{change}. Previous low {money(previous_low, currency)}.", item, public_url),
            )
        )
    elif profile.notify_on_price_drop and dropped and drop >= profile.price_drop_threshold_percent:
        found.append(Alert("price_drop", f"Price drop: {name}", _append_links(change, item, public_url)))

    if (
        profile.notify_on_target_price
        and price is not None
        and target is not None
        and price <= target
        and (old_price is None or old_price > target)
    ):
        found.append(
            Alert(
                "target_price",
                f"Target price reached: {name}",
                _append_links(f"Now {now} (target {money(target, currency)}){promo}", item, public_url),
            )
        )

    if profile.notify_below_median_percent and price is not None and median_90d and median_90d > 0:
        cutoff = median_90d * (1.0 - profile.notify_below_median_percent / 100.0)
        if price <= cutoff and (old_price is None or old_price > cutoff):
            pct_below = (median_90d - price) / median_90d * 100
            found.append(
                Alert(
                    "below_median",
                    f"Below median price: {name}",
                    _append_links(
                        f"Now {now} ({pct_below:.1f}% below 90-day median {money(median_90d, currency)}){promo}",
                        item,
                        public_url,
                    ),
                )
            )

    if profile.notify_on_stock_change and None not in (old_stock, in_stock) and old_stock != in_stock:
        found.append(
            Alert(
                "stock_change",
                f"Stock change: {name}",
                _append_links("Back in stock" if in_stock else "Out of stock", item, public_url),
            )
        )

    return found


def alerts(
    item: Item,
    old_price: float | None,
    old_stock: bool | None,
    previous_low: float | None = None,
    *,
    median_90d: float | None = None,
    public_url: str = "",
) -> list[tuple[str, str]]:
    """Return (title, body) pairs for the changes the item's notification profile wants to hear about."""
    return [
        (a.title, a.body)
        for a in build_alerts(
            item,
            old_price,
            old_stock,
            previous_low,
            median_90d=median_90d,
            public_url=public_url,
        )
    ]


def auto_paused_alert(item: Item, reason: str, public_url: str = "") -> Alert:
    name = display_name(item)
    return Alert(
        "auto_paused",
        f"Checks paused: {name}",
        _append_links(reason, item, public_url),
    )


def product_best_price_alert(
    product: Product, item: Item, previous_best: float | None, public_url: str = ""
) -> Alert | None:
    if item.current_price is None:
        return None
    if previous_best is not None and item.current_price >= previous_best:
        return None
    currency = item.currency or product.currency or infer_currency(item.url or "")
    store = urlparse(item.url or "").hostname or "store"
    prev_text = f" (previous best {money(previous_best, currency)})" if previous_best is not None else ""
    return Alert(
        "product_best_price",
        f"New best store price for {product.name}",
        _append_links(f"{money(item.current_price, currency)} at {store}{prev_text}", item, public_url),
    )


def _log_entry(
    item: Item, alert: Alert, status: str, *, error: str | None = None, attempts: int = 1
) -> NotificationLog:
    profile_id = item.notification_profile.id if item.notification_profile else item.notification_profile_id
    return NotificationLog(
        item_id=item.id,
        profile_id=profile_id,
        event_type=alert.event_type,
        title=alert.title,
        body=alert.body,
        status=status,
        error=error,
        attempts=attempts,
    )


async def deliver_alerts(
    db: AsyncSession,
    item: Item,
    alert_list: list[Alert],
    *,
    screenshot_path: str | None = None,
) -> None:
    profile = item.notification_profile
    if profile is None or not alert_list:
        return

    cooldown = profile.cooldown_minutes or 0
    blocked_types: set[str] = set()
    if cooldown > 0 and item.id is not None:
        since = utcnow() - timedelta(minutes=cooldown)
        event_types = [a.event_type for a in alert_list]
        blocked_types = set(
            (
                await db.scalars(
                    select(NotificationLog.event_type).where(
                        NotificationLog.item_id == item.id,
                        NotificationLog.event_type.in_(event_types),
                        NotificationLog.status == "sent",
                        NotificationLog.created_at >= since,
                    )
                )
            ).all()
        )

    attach = screenshot_path if profile.attach_screenshot and screenshot_path else None
    for alert in alert_list:
        if alert.event_type in blocked_types:
            db.add(_log_entry(item, alert, "suppressed", error=f"Cooldown ({cooldown} min) active", attempts=0))
            continue
        ok = await send(profile.apprise_url, alert.title, alert.body, attach=attach)
        status = "sent" if ok else "failed"
        db.add(_log_entry(item, alert, status, error=None if ok else "Delivery failed", attempts=1 if ok else 3))

    await db.commit()
