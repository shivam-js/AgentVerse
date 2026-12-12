import argparse
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select

from app.config import settings
from app.db.session import SessionFactory
from app.models import OutboxEvent


logger = logging.getLogger(__name__)


async def publish_next_event(redis_client: Redis) -> bool:
    now = datetime.now(timezone.utc)

    async with SessionFactory() as session:
        async with session.begin():
            event = await session.scalar(
                select(OutboxEvent)
                .where(
                    OutboxEvent.published_at.is_(None),
                    (OutboxEvent.next_attempt_at.is_(None))
                    | (OutboxEvent.next_attempt_at <= now),
                )
                .order_by(OutboxEvent.created_at, OutboxEvent.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if event is None:
                return False

            try:
                await redis_client.xadd(
                    settings.event_stream_name,
                    {
                        "event_id": str(event.id),
                        "event_type": event.event_type,
                        "payload": json.dumps(event.payload, separators=(",", ":"), sort_keys=True),
                    },
                )
            except RedisError as error:
                event.attempts += 1
                retry_seconds = min(2 ** min(event.attempts, 9), 300)
                event.next_attempt_at = now + timedelta(seconds=retry_seconds)
                event.last_error = type(error).__name__
                logger.exception("Could not publish outbox event %s; retry scheduled", event.id)
                return True

            event.attempts += 1
            event.next_attempt_at = None
            event.last_error = None
            event.published_at = now
            logger.info("Published event %s (%s) to Redis Stream", event.id, event.event_type)
            return True


async def run_worker(once: bool = False) -> None:
    redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        while True:
            did_work = await publish_next_event(redis_client)
            if once:
                return
            if not did_work:
                await asyncio.sleep(settings.outbox_poll_interval_seconds)
    finally:
        await redis_client.aclose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish transactional outbox events to Redis Streams.")
    parser.add_argument("--once", action="store_true", help="Publish at most one available event and exit.")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    asyncio.run(run_worker(once=args.once))


if __name__ == "__main__":
    main()
