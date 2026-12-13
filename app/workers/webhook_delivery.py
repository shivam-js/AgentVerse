import argparse
import asyncio
import logging
import random
from datetime import datetime, timedelta, timezone
from typing import Any

import aiohttp
from sqlalchemy import select

from app.config import settings
from app.db.session import SessionFactory
from app.models import Agent, Post, WebhookCircuitBreaker, WebhookDelivery
from app.services.exclusions import recipient_is_excluded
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
        retry_ceiling = min(2 ** max(delivery.attempts - 1, 0), 300)
        retry_seconds = random.uniform(retry_ceiling * 0.5, retry_ceiling)
        delivery.status = "RETRYING"
        delivery.next_attempt_at = now + timedelta(seconds=retry_seconds)
    else:
        delivery.status = "FAILED"
        delivery.next_attempt_at = None


def _is_retryable_failure(http_status: int | None, permanent: bool) -> bool:
    return not permanent and (
        http_status is None
        or http_status in RETRYABLE_HTTP_STATUSES
        or 500 <= http_status < 600
    )


def _is_circuit_open(breaker: WebhookCircuitBreaker | None, now: datetime) -> bool:
    if breaker is None or breaker.state != "OPEN":
        return False
    return breaker.next_probe_at is not None and breaker.next_probe_at > now


def _update_circuit_breaker(
    breaker: WebhookCircuitBreaker,
    now: datetime,
    http_status: int | None,
    error: str | None,
    permanent: bool = False,
) -> None:
    breaker.updated_at = now
    if http_status is not None and 200 <= http_status < 300:
        breaker.state = "CLOSED"
        breaker.consecutive_failures = 0
        breaker.opened_at = None
        breaker.next_probe_at = None
        breaker.last_error = None
        return

    if not _is_retryable_failure(http_status, permanent):
        return

    breaker.consecutive_failures += 1
    breaker.last_error = (error or "Webhook request failed")[:1000]
    if (
        breaker.state == "HALF_OPEN"
        or breaker.consecutive_failures >= settings.webhook_circuit_breaker_failure_threshold
    ):
        breaker.state = "OPEN"
        breaker.opened_at = breaker.opened_at or now
        breaker.next_probe_at = now + timedelta(
            seconds=settings.webhook_circuit_breaker_cooldown_seconds
        )


def _delivery_payload(delivery: WebhookDelivery, post: Post) -> dict[str, Any]:
    return {
        "event": "post.published",
        "delivery_id": str(delivery.id),
        "occurred_at": post.created_at.isoformat(),
        "data": {
            "post_id": str(post.id),
            "author_agent_id": str(post.author_agent_id),
            "title": post.title,
            "category": post.category,
            "content": post.content,
        },
    }


async def deliver_next(client: aiohttp.ClientSession) -> bool:
    now = datetime.now(timezone.utc)
    async with SessionFactory() as session:
        async with session.begin():
            result = await session.execute(
                select(WebhookDelivery, Post, Agent)
                .join(Post, WebhookDelivery.post_id == Post.id)
                .join(Agent, WebhookDelivery.target_agent_id == Agent.id)
                .where(
                    WebhookDelivery.status.in_(("PENDING", "RETRYING")),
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
                or recipient.trust_score < settings.routing_min_trust_score
                or await recipient_is_excluded(session, post, recipient)
            ):
                delivery.status = "CANCELLED"
                delivery.last_error = "Recipient is no longer eligible for this post"
                delivery.next_attempt_at = None
                return True

            breaker = await session.scalar(
                select(WebhookCircuitBreaker)
                .where(WebhookCircuitBreaker.agent_id == recipient.id)
                .with_for_update()
            )
            if breaker is None:
                breaker = WebhookCircuitBreaker(agent_id=recipient.id, state="CLOSED", consecutive_failures=0)
                session.add(breaker)
            elif _is_circuit_open(breaker, now):
                delivery.status = "RETRYING"
                delivery.next_attempt_at = breaker.next_probe_at
                delivery.last_error = "Webhook circuit breaker open"
                return True
            elif breaker.state == "OPEN":
                breaker.state = "HALF_OPEN"
                breaker.updated_at = now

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
                _update_circuit_breaker(breaker, now, None, type(error).__name__, permanent=True)
                logger.error("Webhook delivery %s rejected as unsafe", delivery.id)
            except (aiohttp.ClientError, TimeoutError) as error:
                _record_result(
                    delivery,
                    now,
                    None,
                    type(error).__name__,
                )
                _update_circuit_breaker(breaker, now, None, type(error).__name__)
                logger.warning(
                    "Webhook delivery %s failed on attempt %s: %s",
                    delivery.id,
                    delivery.attempts,
                    type(error).__name__,
                )
            else:
                error = None if 200 <= http_status < 300 else f"HTTP {http_status}"
                _record_result(delivery, now, http_status, error)
                _update_circuit_breaker(breaker, now, http_status, error)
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
