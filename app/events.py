"""In-process async event bus for Server-Sent Events (SSE)."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any


class EventBus:
    def __init__(self, max_queue_size: int = 100):
        self._subscribers: set[asyncio.Queue[tuple[str, dict[str, Any]]]] = set()
        self._max_queue_size = max_queue_size

    def publish(self, event: str, data: dict[str, Any]) -> None:
        for queue in list(self._subscribers):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait((event, data))
            except asyncio.QueueFull:
                pass

    @asynccontextmanager
    async def subscription(self) -> AsyncGenerator[asyncio.Queue[tuple[str, dict[str, Any]]], None]:
        queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue(maxsize=self._max_queue_size)
        self._subscribers.add(queue)
        try:
            yield queue
        finally:
            self._subscribers.discard(queue)


bus = EventBus()
