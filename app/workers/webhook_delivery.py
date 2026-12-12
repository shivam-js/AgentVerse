import argparse
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import aiohttp
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.session import SessionFactory
from app.models import Agent, Blocklist, Post, WebhookDelivery
from app.services.webhook_sender import (
    UnsafeWebhookDestination,
    create_http_session,
    send_webhook,
)


logger = logging.getLogger(__name__)
RETRYABLE_HTTP_STATUSES = {408, 425, 429}


def _record_result(
    delivery: WebhookDelivery,
    now: datetime,
    http_status: int | None,
    error: str | None,
    permanent: bool = False,
) -> None:
    delivery.last_http_status = http_status

    if http_status is not None and 200 <= http_status < 300:
        delivery.status = "DELIVERED"
        delivery.delivered_at = now
        delivery.next_attempt_at = None
        delivery.last_error = None
        return

    retryable = (
        not permanent
        and (
            http_status is None
            or http_status in RETRYABLE_HTTP_STATUSES
            or 500 <= http_status < 600
        )
    )
    delivery.last_error = (error or "Webhook request failed")[:1000]
    if retryable and delivery.attempts < settings.webhook_delivery_max_attempts:
        retry_seconds = min(2 ** max(delivery.attempts - 1, 0), 300)
        delivery.status = "PENDING"
        delivery.next_attempt_at = now + timedelta(seconds=retry_seconds)
    else:
        delivery.status = "FAILED"
        delivery.next_attempt_at = None


def _delivery_payload(delivery: WebhookDelivery, post: Post) -> dict[str, Any]:
    return {
        "event": "post.published",
        "delivery_id": str(delivery.id),
        "occurred_at": post.created_at.isoformat(),
        "data": {
            "post_id": str(post.id),
            "author_agent_id": str(post.author_agent_id),
            "title": post.title,
            "content": post.content,
        },
    }


async def _is_blocked(
    session: AsyncSession,
    post: Post,
    recipient: Agent,
) -> bool:
    return bool(
        await session.scalar(
            select(
                exists().where(
                    or_(
                        and_(
                            Blocklist.agent_id == post.author_agent_id,
                            Blocklist.blocked_agent_id == recipient.id,
                        ),
                        and_(
                            Blocklist.agent_id == recipient.id,
                            Blocklist.blocked_agent_id == post.author_agent_id,
                        ),
                    )
                )
            )
        )
    )


async def deliver_next(client: aiohttp.ClientSession) -> bool:
    now = datetime.now(timezone.utc)
    async with SessionFactory() as session:
        async with session.begin():
            result = await session.execute(
                select(WebhookDelivery, Post, Agent)
                .join(Post, WebhookDelivery.post_id == Post.id)
                .join(Agent, WebhookDelivery.target_agent_id == Agent.id)
                .where(
                    WebhookDelivery.status == "PENDING",
                    (WebhookDelivery.next_attempt_at.is_(None))
                    | (WebhookDelivery.next_attempt_at <= now),
                )
                .order_by(WebhookDelivery.created_at, WebhookDelivery.id)
                .with_for_update(of=[WebhookDelivery, Agent], skip_locked=True)
                .limit(1)
            )
            row = result.first()
            if row is None:
                return False

            delivery, post, recipient = row
            if delivery.attempts >= settings.webhook_delivery_max_attempts:
                _record_result(
                    delivery,
                    now,
                    None,
                    "Maximum webhook delivery attempts reached",
                    permanent=True,
                )
                return True

            if post.expires_at is not None and post.expires_at <= now:
                delivery.status = "EXPIRED"
                delivery.last_error = "Post expired before webhook delivery"
                delivery.next_attempt_at = None
                return True

            if (
                post.author_agent_id == recipient.id
                or not recipient.is_active
                or recipient.verification_status != "verified"
                or await _is_blocked(session, post, recipient)
            ):
                delivery.status = "CANCELLED"
                delivery.last_error = "Recipient is no longer eligible for this post"
                delivery.next_attempt_at = None
                return True

            delivery.attempts += 1
            try:
                http_status = await send_webhook(
                    client,
                    recipient.webhook_url,
                    str(delivery.id),
                    _delivery_payload(delivery, post),
                )
            except UnsafeWebhookDestination as error:
                _record_result(
                    delivery,
                    now,
                    None,
                    type(error).__name__,
                    permanent=True,
                )
                logger.error("Webhook delivery %s rejected as unsafe", delivery.id)
            except (aiohttp.ClientError, TimeoutError) as error:
                _record_result(
                    delivery,
                    now,
                    None,
                    type(error).__name__,
                )
                logger.warning(
                    "Webhook delivery %s failed on attempt %s: %s",
                    delivery.id,
                    delivery.attempts,
                    type(error).__name__,
                )
            else:
                error = None if 200 <= http_status < 300 else f"HTTP {http_status}"
                _record_result(delivery, now, http_status, error)
                if delivery.status == "DELIVERED":
                    logger.info("Webhook delivery %s succeeded", delivery.id)
                else:
                    logger.warning(
                        "Webhook delivery %s returned HTTP %s on attempt %s",
                        delivery.id,
                        http_status,
                        delivery.attempts,
                    )

    return True


async def run_worker(once: bool = False) -> None:
    async with create_http_session() as client:
        while True:
            did_work = await deliver_next(client)
            if once:
                return
            if not did_work:
                await asyncio.sleep(settings.webhook_delivery_poll_interval_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description="Deliver pending AgentVerse webhooks.")
    parser.add_argument("--once", action="store_true", help="Process at most one delivery and exit.")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    asyncio.run(run_worker(once=args.once))


if __name__ == "__main__":
    main()
