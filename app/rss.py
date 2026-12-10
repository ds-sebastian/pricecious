"""Atom 1.0 XML feed of recent price drops, deals, and restock alerts."""

from html import escape

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import utcnow
from app.models import Item, NotificationLog


def _atom_entry(entry_id: str, title: str, link: str, updated: str, summary: str) -> str:
    return (
        f"  <entry>\n"
        f"    <id>{escape(entry_id)}</id>\n"
        f"    <title>{escape(title)}</title>\n"
        f'    <link href="{escape(link)}" />\n'
        f"    <updated>{escape(updated)}</updated>\n"
        f"    <summary>{escape(summary)}</summary>\n"
        f"  </entry>"
    )


async def render_atom_feed(db: AsyncSession, public_url: str = "") -> str:
    base = public_url.rstrip("/")
    feed_id = f"{base or 'urn:pricecious'}/feed.xml"

    logs = (
        await db.scalars(
            select(NotificationLog)
            .where(NotificationLog.status == "sent")
            .order_by(NotificationLog.created_at.desc())
            .limit(50)
        )
    ).all()

    if logs:
        updated = logs[0].created_at.isoformat()
        entries = [
            _atom_entry(
                f"{feed_id}#log-{log.id}",
                log.title,
                f"{base}/items/{log.item_id}" if (base and log.item_id) else (base or "urn:pricecious"),
                log.created_at.isoformat(),
                log.body,
            )
            for log in logs
        ]
    else:
        items = (
            await db.scalars(
                select(Item)
                .where(Item.current_price.is_not(None), Item.last_checked.is_not(None))
                .order_by(Item.last_checked.desc())
                .limit(25)
            )
        ).all()
        updated = (items[0].last_checked if items and items[0].last_checked else utcnow()).isoformat()
        entries = [
            _atom_entry(
                f"{feed_id}#item-{item.id}-{(ts := (item.last_checked or utcnow()).isoformat())}",
                f"{item.name or item.url}: {item.current_price:.2f} {item.currency or ''}".strip(),
                f"{base}/items/{item.id}" if base else item.url,
                ts,
                item.url,
            )
            for item in items
        ]

    body = "\n".join(entries)
    return (
        f'<?xml version="1.0" encoding="utf-8"?>\n'
        f'<feed xmlns="http://www.w3.org/2005/Atom">\n'
        f"  <id>{escape(feed_id)}</id>\n"
        f"  <title>Pricecious Price Updates</title>\n"
        f"  <updated>{escape(updated)}</updated>\n"
        f'  <link rel="self" href="{escape(feed_id)}" />\n'
        f"{body}\n"
        f"</feed>\n"
    )
