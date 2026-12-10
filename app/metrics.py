"""Prometheus text metrics exposition."""

import threading

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Item


class _MetricsState:
    duration_sum: float = 0.0
    duration_count: int = 0


_lock = threading.Lock()
_counters: dict[str, int] = {
    "checks_ok": 0,
    "checks_skipped": 0,
    "checks_failed": 0,
    "http_fast_path": 0,
    "ai_calls": 0,
    "ai_skips": 0,
}
_state = _MetricsState()


def inc(name: str, amount: int = 1) -> None:
    with _lock:
        _counters[name] = _counters.get(name, 0) + amount


def observe_duration(seconds: float) -> None:
    with _lock:
        _state.duration_sum += max(0.0, seconds)
        _state.duration_count += 1


async def render_prometheus(db: AsyncSession) -> str:
    row = (
        await db.execute(
            select(
                func.count(Item.id),
                func.count(Item.id).filter(Item.is_active.is_(True)),
                func.count(Item.id).filter(Item.is_refreshing.is_(True)),
                func.count(Item.id).filter(Item.last_error.is_not(None)),
                func.coalesce(func.sum(Item.ai_calls), 0),
                func.coalesce(func.sum(Item.ai_skips), 0),
                func.coalesce(func.sum(Item.ai_input_tokens), 0),
                func.coalesce(func.sum(Item.ai_output_tokens), 0),
                func.coalesce(func.sum(Item.ai_cost_usd), 0.0),
            )
        )
    ).one()
    total, active, refreshing, errored, db_calls, db_skips, in_tok, out_tok, cost = row

    with _lock:
        c = dict(_counters)
        dur_sum, dur_cnt = _state.duration_sum, _state.duration_count

    specs: list[tuple[str, str, str, list[tuple[str, str]]]] = [
        ("pricecious_items_total", "gauge", "Total tracked items", [("", str(int(total or 0)))]),
        ("pricecious_items_active", "gauge", "Active tracked items", [("", str(int(active or 0)))]),
        ("pricecious_items_refreshing", "gauge", "Items currently refreshing", [("", str(int(refreshing or 0)))]),
        ("pricecious_items_error", "gauge", "Items with an active error or warning", [("", str(int(errored or 0)))]),
        (
            "pricecious_ai_calls_total",
            "counter",
            "Total persisted AI extraction calls",
            [("", str(int(db_calls or 0)))],
        ),
        ("pricecious_ai_skips_total", "counter", "Total persisted AI skips", [("", str(int(db_skips or 0)))]),
        (
            "pricecious_ai_tokens_total",
            "counter",
            "Total AI tokens consumed",
            [('{type="input"}', str(int(in_tok or 0))), ('{type="output"}', str(int(out_tok or 0)))],
        ),
        (
            "pricecious_ai_cost_usd_total",
            "counter",
            "Estimated cumulative AI cost in USD",
            [("", f"{float(cost or 0.0):.6f}")],
        ),
        (
            "pricecious_checks_total",
            "counter",
            "Process checks completed since startup",
            [
                ('{status="ok"}', str(c["checks_ok"])),
                ('{status="skipped"}', str(c["checks_skipped"])),
                ('{status="failed"}', str(c["checks_failed"])),
            ],
        ),
        (
            "pricecious_http_fast_path_total",
            "counter",
            "Checks resolved via Tier-0 HTTP extraction",
            [("", str(c["http_fast_path"]))],
        ),
    ]

    lines: list[str] = []
    for name, kind, help_text, samples in specs:
        lines.extend((f"# HELP {name} {help_text}", f"# TYPE {name} {kind}"))
        lines.extend(f"{name}{labels} {val}" for labels, val in samples)
    lines.extend(
        [
            "# HELP pricecious_check_duration_seconds Cumulative check duration",
            "# TYPE pricecious_check_duration_seconds summary",
            f"pricecious_check_duration_seconds_sum {dur_sum:.3f}",
            f"pricecious_check_duration_seconds_count {dur_cnt}",
        ]
    )
    return "\n".join(lines) + "\n"
