"""Minimal async Chrome DevTools Protocol (CDP) WebSocket client."""

import asyncio
import inspect
import itertools
import json
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

import websockets

logger = logging.getLogger(__name__)

EventCallback = Callable[[dict[str, Any]], Awaitable[None] | None]


class CDPError(Exception):
    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


class CDPClient:
    """Multiplexed async JSON-RPC client over a single CDP WebSocket connection."""

    def __init__(self, ws: Any):
        self._ws = ws
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._listeners: dict[tuple[str | None, str], list[EventCallback]] = {}
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._closed = False
        self._reader_task = asyncio.create_task(self._reader())

    @classmethod
    async def connect(cls, ws_url: str, *, open_timeout: float = 15.0) -> "CDPClient":
        ws = await websockets.connect(
            ws_url,
            max_size=32 * 1024 * 1024,
            open_timeout=open_timeout,
            ping_interval=20.0,
            ping_timeout=20.0,
        )
        return cls(ws)

    @property
    def is_connected(self) -> bool:
        return not self._closed and not self._reader_task.done()

    def on(self, method: str, callback: EventCallback, session_id: str | None = None) -> Callable[[], None]:
        key = (session_id, method)
        self._listeners.setdefault(key, []).append(callback)

        def unsubscribe() -> None:
            handlers = self._listeners.get(key)
            if handlers and callback in handlers:
                handlers.remove(callback)
                if not handlers:
                    self._listeners.pop(key, None)

        return unsubscribe

    def remove_session_listeners(self, session_id: str) -> None:
        for key in [k for k in self._listeners if k[0] == session_id]:
            self._listeners.pop(key, None)

    async def send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        session_id: str | None = None,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        if not self.is_connected:
            raise CDPError("CDP connection is closed")

        msg_id = next(self._ids)
        payload: dict[str, Any] = {"id": msg_id, "method": method}
        if params:
            payload["params"] = params
        if session_id:
            payload["sessionId"] = session_id

        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[msg_id] = future
        try:
            await self._ws.send(json.dumps(payload))
            return await asyncio.wait_for(future, timeout=timeout)
        except TimeoutError as exc:
            raise CDPError(f"CDP command {method} timed out after {timeout}s") from exc
        finally:
            self._pending.pop(msg_id, None)

    async def _run_awaitable(self, aw: Awaitable[Any]) -> None:
        try:
            await aw
        except Exception:
            logger.debug("Unhandled CDP event handler error", exc_info=True)

    def _handle_message(self, msg: dict[str, Any]) -> None:
        if "id" in msg:
            fut = self._pending.get(msg["id"])
            if fut and not fut.done():
                if err := msg.get("error"):
                    fut.set_exception(CDPError(err.get("message", "CDP error"), err.get("code")))
                else:
                    fut.set_result(msg.get("result") or {})
            return

        method = msg.get("method")
        if not method:
            return
        session_id = msg.get("sessionId")
        params = msg.get("params") or {}
        callbacks = list(self._listeners.get((session_id, method), []))
        if session_id is not None:
            callbacks.extend(self._listeners.get((None, method), []))
        for cb in callbacks:
            try:
                result = cb(params)
            except Exception:
                logger.debug("Unhandled CDP event handler error", exc_info=True)
                continue
            if inspect.isawaitable(result):
                task = asyncio.create_task(self._run_awaitable(result))
                self._bg_tasks.add(task)
                task.add_done_callback(self._bg_tasks.discard)

    async def _reader(self) -> None:
        try:
            async for raw in self._ws:
                self._handle_message(json.loads(raw))
        except Exception as exc:
            if not self._closed:
                logger.debug("CDP reader stopped: %s", exc)
        finally:
            self._closed = True
            for fut in list(self._pending.values()):
                if not fut.done():
                    fut.set_exception(CDPError("CDP connection closed"))
            self._pending.clear()

    async def close(self) -> None:
        self._closed = True
        with suppress(Exception):
            await self._ws.close()
        if not self._reader_task.done():
            self._reader_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await self._reader_task
        for task in list(self._bg_tasks):
            task.cancel()
        if self._bg_tasks:
            await asyncio.gather(*self._bg_tasks, return_exceptions=True)
        self._listeners.clear()
