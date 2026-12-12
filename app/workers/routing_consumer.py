import argparse
import asyncio
import json
import logging
import os
import socket
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError, ResponseError
from requests.exceptions import RequestException
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.services.routing import PermanentRoutingError, route_published_post


logger = logging.getLogger(__name__)


def _consumer_name() -> str:
    instance_name = os.getenv("HOSTNAME", socket.gethostname())
    return f"{settings.routing_consumer_name}:{instance_name}"


async def ensure_consumer_group(redis_client: Redis) -> None:
    try:
        await redis_client.xgroup_create(
            settings.event_stream_name,
            settings.routing_consumer_group,
            id="0-0",
            mkstream=True,
        )
    except ResponseError as error:
        if "BUSYGROUP" not in str(error):
            raise


async def _delivery_count(
    redis_client: Redis,
    stream_message_id: str,
) -> int:
    pending = await redis_client.xpending_range(
        settings.event_stream_name,
        settings.routing_consumer_group,
        min=stream_message_id,
        max=stream_message_id,
        count=1,
    )
    if not pending:
        return 0
    return int(pending[0]["times_delivered"])


async def _dead_letter(
    redis_client: Redis,
    stream_message_id: str,
    message: dict[str, str],
    failure: str,
    delivery_count: int,
) -> None:
    await redis_client.xadd(
        settings.dead_letter_stream_name,
        {
            "event_id": message.get("event_id", ""),
            "event_type": message.get("event_type", ""),
            "payload": message.get("payload", ""),
            "source_stream": settings.event_stream_name,
            "source_message_id": stream_message_id,
            "failure": failure[:1000],
            "delivery_count": str(delivery_count),
        },
    )
    await redis_client.xack(
        settings.event_stream_name,
        settings.routing_consumer_group,
        stream_message_id,
    )
    logger.error(
        "Moved event %s (stream ID %s) to dead-letter stream after %s attempts",
        message.get("event_id", ""),
        stream_message_id,
        delivery_count,
    )


async def process_message(
    redis_client: Redis,
    stream_message_id: str,
    message: dict[str, str],
) -> None:
    delivery_count = await _delivery_count(redis_client, stream_message_id)

    try:
        event_id = UUID(message["event_id"])
        event_type = message["event_type"]
        payload: Any = json.loads(message["payload"])
        if event_type != "post.published":
            raise PermanentRoutingError(f"Unsupported event type: {event_type}")
        if not isinstance(payload, dict):
            raise PermanentRoutingError("post.published event payload must be a JSON object")

        result = await route_published_post(event_id, payload)
        await redis_client.xack(
            settings.event_stream_name,
            settings.routing_consumer_group,
            stream_message_id,
        )
        logger.info(
            "Processed event %s: %s candidates, %s delivery targets%s",
            event_id,
            result.candidate_count,
            result.recipient_count,
            " (duplicate)" if result.duplicate else "",
        )
    except (KeyError, ValueError, RedisError, SQLAlchemyError, RequestException, RuntimeError) as error:
        logger.exception("Routing event %s failed", message.get("event_id", stream_message_id))
        if delivery_count >= settings.routing_max_delivery_attempts:
            await _dead_letter(
                redis_client,
                stream_message_id,
                message,
                f"{type(error).__name__}: {error}",
                delivery_count,
            )


async def _read_reclaimed(redis_client: Redis, consumer_name: str) -> list[tuple[str, dict[str, str]]]:
    _, messages, _ = await redis_client.xautoclaim(
        settings.event_stream_name,
        settings.routing_consumer_group,
        consumer_name,
        min_idle_time=settings.routing_reclaim_idle_ms,
        start_id="0-0",
        count=10,
    )
    return messages


async def _read_new(redis_client: Redis, consumer_name: str) -> list[tuple[str, dict[str, str]]]:
    streams = await redis_client.xreadgroup(
        settings.routing_consumer_group,
        consumer_name,
        {settings.event_stream_name: ">"},
        count=10,
        block=1000,
    )
    if not streams:
        return []

    return streams[0][1]


async def run_worker(once: bool = False) -> None:
    redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
    consumer_name = _consumer_name()
    try:
        await ensure_consumer_group(redis_client)
        while True:
            messages = await _read_reclaimed(redis_client, consumer_name)
            if not messages:
                messages = await _read_new(redis_client, consumer_name)
            for stream_message_id, message in messages:
                await process_message(redis_client, stream_message_id, message)
            if once:
                return
    finally:
        await redis_client.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Route post events from Redis Streams.")
    parser.add_argument("--once", action="store_true", help="Process at most one event batch and exit.")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    asyncio.run(run_worker(once=args.once))


if __name__ == "__main__":
    main()
