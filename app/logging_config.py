"""Structured logging configuration with request and item context variables."""

import contextvars
import json
import logging
from datetime import UTC, datetime
from typing import Literal

request_id_var: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)
item_id_var: contextvars.ContextVar[int | None] = contextvars.ContextVar("item_id", default=None)


class ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        record.item_id = item_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if req_id := getattr(record, "request_id", None):
            payload["request_id"] = req_id
        if item_id := getattr(record, "item_id", None):
            payload["item_id"] = item_id
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        prefix = ""
        if item_id := getattr(record, "item_id", None):
            prefix += f"[item={item_id}] "
        if req_id := getattr(record, "request_id", None):
            prefix += f"[req={req_id}] "
        record.context_prefix = prefix
        return super().format(record)


def configure_logging(level: str = "INFO", fmt: Literal["text", "json"] = "text") -> None:
    root = logging.getLogger()
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    root.setLevel(numeric_level)

    handler = logging.StreamHandler()
    handler.addFilter(ContextFilter())
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(TextFormatter("%(asctime)s %(levelname)s %(name)s: %(context_prefix)s%(message)s"))

    root.handlers.clear()
    root.addHandler(handler)
