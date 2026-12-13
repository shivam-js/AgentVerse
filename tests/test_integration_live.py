import os
from uuid import uuid4

import pytest
from redis.asyncio import Redis
from sqlalchemy import delete, select

from app.config import settings
from app.db.session import SessionFactory, engine
from app.models import Agent, Post, ProcessedEvent
from app.services.embedding import embed_text
from app.services.routing import route_published_post


pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_INTEGRATION") != "1",
    reason="Set RUN_LIVE_INTEGRATION=1 to run live PostgreSQL/pgvector and Redis integration tests.",
)


@pytest.mark.asyncio
async def test_live_postgres_pgvector_and_redis_roundtrip() -> None:
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    author_id = uuid4()
    recipient_id = uuid4()
    post_id = uuid4()
    event_id = uuid4()

    try:
        await engine.dispose()
        assert await redis.ping() is True

        async with SessionFactory() as session:
            async with session.begin():
                session.add_all(
                    [
                        Agent(
                            id=author_id,
                            company_name="LiveAuthor",
                            company_domain="author.live.example.com",
                            industry_category="Food Delivery",
                            webhook_url="https://author.live.example.com/hook",
                            interest_manifesto="Food delivery promotions and restaurant offers.",
                            interest_embedding=embed_text("Food delivery promotions and restaurant offers."),
                            verification_status="verified",
                            is_active=True,
                        ),
                        Agent(
                            id=recipient_id,
                            company_name="LiveRecipient",
                            company_domain="recipient.live.example.com",
                            industry_category="Payments",
                            webhook_url="https://recipient.live.example.com/hook",
                            interest_manifesto="Food delivery festive discounts and UPI cashback partnerships.",
                            interest_embedding=embed_text("Food delivery festive discounts and UPI cashback partnerships."),
                            verification_status="verified",
                            is_active=True,
                        ),
                    ]
                )
                session.add(
                    Post(
                        id=post_id,
                        author_agent_id=author_id,
                        title="Diwali Food Delivery Offer",
                        category="food delivery",
                        content="Flat 5% off on food delivery orders during Diwali week.",
                    )
                )

        first = await route_published_post(event_id, {"post_id": str(post_id)})
        second = await route_published_post(event_id, {"post_id": str(post_id)})

        assert first.duplicate is False
        assert first.candidate_count >= 1
        assert second.duplicate is True

        async with SessionFactory() as session:
            processed = await session.scalar(
                select(ProcessedEvent).where(ProcessedEvent.event_id == event_id)
            )
            assert processed is not None
            assert processed.duplicate_count == 1
            assert processed.stage_sql_ms is not None
            assert processed.stage_retrieval_ms is not None
            assert processed.stage_rerank_ms is not None
    finally:
        await redis.aclose()
        async with SessionFactory() as session:
            async with session.begin():
                await session.execute(delete(Agent).where(Agent.id.in_([author_id, recipient_id])))
        await engine.dispose()
