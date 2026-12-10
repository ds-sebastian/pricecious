import asyncio
import json

import pytest

from app.cdp import CDPClient, CDPError


class FakeWebSocket:
    def __init__(self):
        self.sent: list[dict] = []
        self.incoming: asyncio.Queue[str | None] = asyncio.Queue()
        self.closed = False

    async def send(self, raw: str) -> None:
        self.sent.append(json.loads(raw))

    async def close(self) -> None:
        self.closed = True
        await self.incoming.put(None)

    def __aiter__(self):
        return self

    async def __anext__(self):
        item = await self.incoming.get()
        if item is None:
            raise StopAsyncIteration
        return item


async def test_cdp_client_correlates_responses_errors_and_events():
    ws = FakeWebSocket()
    client = CDPClient(ws)
    seen_events: list[dict] = []
    client.on("Page.domContentEventFired", seen_events.append, session_id="s1")

    send_task = asyncio.create_task(client.send("Runtime.evaluate", {"expression": "1+1"}, session_id="s1"))
    await asyncio.sleep(0)
    req_id = ws.sent[0]["id"]
    assert ws.sent[0]["sessionId"] == "s1"

    await ws.incoming.put(json.dumps({"method": "Page.domContentEventFired", "sessionId": "s1", "params": {"t": 1}}))
    await ws.incoming.put(json.dumps({"id": req_id, "result": {"result": {"value": 2}}}))
    res = await send_task
    assert res == {"result": {"value": 2}}
    await asyncio.sleep(0)
    assert seen_events == [{"t": 1}]

    err_task = asyncio.create_task(client.send("Bad.Method"))
    await asyncio.sleep(0)
    err_id = ws.sent[1]["id"]
    await ws.incoming.put(json.dumps({"id": err_id, "error": {"code": -32601, "message": "Not found"}}))
    with pytest.raises(CDPError, match="Not found"):
        await err_task

    client.remove_session_listeners("s1")
    await client.close()
    assert not client.is_connected
