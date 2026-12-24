"""Pushes attendance events to dashboards over WebSocket.

With REDIS_URL set, events go through Redis pub/sub so every backend replica
receives them; without it they stay in this process. Teachers only receive
events for people in their own groups.
"""
import asyncio
import json
import logging

from fastapi import WebSocket

log = logging.getLogger(__name__)
CHANNEL = "attendance:live"


class Broadcaster:
    def __init__(self) -> None:
        # websocket -> allowed group ids (None = everything)
        self.clients: dict[WebSocket, set[int] | None] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        self.redis_url: str | None = None
        self._redis_sync = None
        self._task: asyncio.Task | None = None

    async def start(self, redis_url: str | None) -> None:
        self.loop = asyncio.get_running_loop()
        self.redis_url = redis_url
        if redis_url:
            import redis

            self._redis_sync = redis.Redis.from_url(redis_url, socket_timeout=2, socket_connect_timeout=2)
            self._task = asyncio.create_task(self._subscribe())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
        if self._redis_sync is not None:
            self._redis_sync.close()

    def add(self, ws: WebSocket, groups: set[int] | None) -> None:
        self.clients[ws] = groups

    def discard(self, ws: WebSocket) -> None:
        self.clients.pop(ws, None)

    async def _subscribe(self) -> None:
        import redis.asyncio as aioredis

        while True:
            client = None
            try:
                client = aioredis.Redis.from_url(self.redis_url)
                pubsub = client.pubsub()
                await pubsub.subscribe(CHANNEL)
                async for msg in pubsub.listen():
                    if msg["type"] == "message":
                        await self._fanout(json.loads(msg["data"]))
            except asyncio.CancelledError:
                if client:
                    await client.aclose()
                return
            except Exception as e:
                log.warning("Redis subscription lost (%s), retrying in 3 s", e)
                if client:
                    await client.aclose()
                await asyncio.sleep(3)

    def publish(self, message: dict) -> None:
        """Safe to call from sync route handlers (which run in a thread pool)."""
        if self._redis_sync is not None:
            try:
                self._redis_sync.publish(CHANNEL, json.dumps(message, default=str))
                return
            except Exception as e:
                log.warning("Redis publish failed (%s); delivering to this replica only", e)
        if self.loop is not None and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self._fanout(message)))

    async def _fanout(self, message: dict) -> None:
        text = json.dumps(message, default=str)
        group = message.get("group_id")
        for ws, allowed in list(self.clients.items()):
            if allowed is not None and message.get("type") == "event" and group not in allowed:
                continue
            try:
                await ws.send_text(text)
            except Exception:
                self.discard(ws)


broadcaster = Broadcaster()
