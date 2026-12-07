import asyncio
import json
import logging
import time
from redis import Redis
from redis.asyncio import Redis as AsyncRedis
from app.core.config import settings

log = logging.getLogger("menmozhi.realtime")

def publish_event(channel: str, event: str, data: dict):
    """Best-effort low-latency publish. Durable state remains in PostgreSQL."""
    client = None
    try:
        client = Redis.from_url(settings.VALKEY_URL, socket_connect_timeout=2, socket_timeout=2)
        client.publish(channel, json.dumps({"event": event, "data": data}, default=str, separators=(",", ":")))
    except Exception:
        log.exception("Realtime publish failed channel=%s event=%s", channel, event)
    finally:
        if client is not None:
            try: client.close()
            except Exception: pass

def encode_sse(event: str, data: dict):
    return f"event: {event}\ndata: {json.dumps(data, default=str, separators=(',', ':'))}\n\n"

async def redis_event_stream(channel: str, initial: dict | None = None):
    """Authenticated callers receive Redis events over SSE; Redis is not used as storage."""
    client = AsyncRedis.from_url(settings.VALKEY_URL, decode_responses=True, socket_connect_timeout=3)
    pubsub = client.pubsub()
    await pubsub.subscribe(channel)
    last_ping = time.monotonic()
    try:
        if initial is not None:
            yield encode_sse("snapshot", initial)
        yield ": connected\n\n"
        while True:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
            if message and message.get("type") == "message":
                try:
                    payload = json.loads(message.get("data") or "{}")
                    yield encode_sse(payload.get("event", "update"), payload.get("data") or {})
                except Exception:
                    log.exception("Invalid realtime event on channel=%s", channel)
            elif time.monotonic() - last_ping >= 15:
                yield ": keep-alive\n\n"
                last_ping = time.monotonic()
            await asyncio.sleep(0.15)
    except asyncio.CancelledError:
        raise
    finally:
        try: await pubsub.unsubscribe(channel)
        finally:
            await pubsub.aclose()
            await client.aclose()
