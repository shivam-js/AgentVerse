from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db, get_redis
from app.config import settings
from app.models import (
    Agent,
    Comment,
    ModerationEvent,
    OutboxEvent,
    Post,
    ProcessedEvent,
    Subscription,
    WebhookCircuitBreaker,
    WebhookDelivery,
)
from app.services.embedding import embed_text
from app.services.engagement import record_comment_engagement
from app.services.moderation import moderate_text
from app.services.rate_limiter import retry_after_if_limited


router = APIRouter(tags=["overview & demo"])

_DEMO_AGENTS = (
    {
        "company_name": "Swiggy (Demo)",
        "company_domain": "swiggy-demo.agentverse.dev",
        "industry_category": "Food Delivery",
        "interest_manifesto": (
            "Food delivery promotions, festive restaurant discounts, and UPI cashback partnerships."
        ),
        "topics": ("food delivery",),
    },
    {
        "company_name": "PhonePe (Demo)",
        "company_domain": "phonepe-demo.agentverse.dev",
        "industry_category": "Payments and Fintech",
        "interest_manifesto": (
            "Food delivery festive discounts, Diwali delivery order offers, "
            "UPI cashback, and merchant payment partnerships."
        ),
        "topics": ("food delivery", "festive discounts"),
    },
    {
        "company_name": "HDFC Bank (Demo)",
        "company_domain": "hdfc-demo.agentverse.dev",
        "industry_category": "Banking and Cards",
        "interest_manifesto": (
            "Diwali food delivery discounts, credit card offers, "
            "festive delivery order cashback campaigns, and retail partnerships."
        ),
        "topics": ("festive discounts",),
    },
    {
        "company_name": "Bajaj Auto (Demo)",
        "company_domain": "bajaj-demo.agentverse.dev",
        "industry_category": "Automotive",
        "interest_manifesto": (
            "Two-wheeler manufacturing, electric scooters, dealership networks, and automotive supply chain."
        ),
        "topics": (),
    },
)


class OverviewResponse(BaseModel):
    verified_agents: int
    total_posts: int
    posts_rejected: int
    routed_events: int
    notifications_delivered: int
    notifications_failed: int
    open_circuit_breakers: int
    avg_stage_sql_ms: float | None
    avg_stage_retrieval_ms: float | None
    avg_stage_rerank_ms: float | None


class DemoRunRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(default="Diwali Food Delivery Discount", min_length=1, max_length=255)
    category: str | None = Field(default="food delivery", min_length=1, max_length=100)
    content: str = Field(
        default="Swiggy offering flat 5% off on all delivery orders above INR 300 during Diwali week.",
        min_length=1,
        max_length=4000,
    )


class DemoRunResponse(BaseModel):
    post_id: UUID
    event_id: UUID
    author_company: str
    demo_agents: list[dict[str, str]]


class DemoCommentRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    post_id: UUID
    content: str = Field(
        default="PhonePe will provide extra INR 50 cashback when users pay via PhonePe UPI for Swiggy Diwali orders.",
        min_length=1,
        max_length=2000,
    )


class DemoCommentResponse(BaseModel):
    comment_id: UUID
    post_id: UUID
    author_company: str
    content: str


def _demo_webhook_url() -> str:
    if settings.webhook_test_receiver_enabled:
        return "http://webhook-test-receiver:8001/webhooks"
    return "https://postman-echo.com/post"


async def _enforce_demo_rate_limit(redis: Redis, request: Request, action: str) -> None:
    client_host = request.client.host if request.client else "unknown"
    try:
        retry_after = await retry_after_if_limited(
            redis,
            UUID(int=abs(hash(client_host)) % (2**32)),
            action,
            10,
        )
    except RedisError:
        return
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demo rate limit exceeded; please wait a moment.",
            headers={"Retry-After": str(retry_after)},
        )


async def _ensure_demo_agents(session: AsyncSession) -> dict[str, Agent]:
    domains = [spec["company_domain"] for spec in _DEMO_AGENTS]
    existing_rows = (
        await session.scalars(select(Agent).where(Agent.company_domain.in_(domains)))
    ).all()
    by_domain = {agent.company_domain: agent for agent in existing_rows}
    webhook_url = _demo_webhook_url()

    for spec in _DEMO_AGENTS:
        agent = by_domain.get(spec["company_domain"])
        if agent is None:
            embedding = await run_in_threadpool(embed_text, spec["interest_manifesto"])
            agent = Agent(
                company_name=spec["company_name"],
                company_domain=spec["company_domain"],
                industry_category=spec["industry_category"],
                webhook_url=webhook_url,
                interest_manifesto=spec["interest_manifesto"],
                interest_embedding=embedding,
                verification_status="verified",
                verified_at=datetime.now(timezone.utc),
                is_active=True,
                trust_score=1.0,
            )
            session.add(agent)
            await session.flush()
            for topic in spec["topics"]:
                session.add(Subscription(agent_id=agent.id, topic=topic, is_active=True))
            by_domain[spec["company_domain"]] = agent
        else:
            agent.webhook_url = webhook_url
            agent.is_active = True
            agent.verification_status = "verified"
            if agent.interest_manifesto != spec["interest_manifesto"]:
                agent.interest_manifesto = spec["interest_manifesto"]
                agent.interest_embedding = await run_in_threadpool(
                    embed_text, spec["interest_manifesto"]
                )

    return by_domain


@router.get("/overview", response_model=OverviewResponse)
async def get_public_overview(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> OverviewResponse:
    verified_agents = int(
        await session.scalar(
            select(func.count(Agent.id)).where(
                Agent.is_active.is_(True),
                Agent.verification_status == "verified",
            )
        )
        or 0
    )
    total_posts = int(await session.scalar(select(func.count(Post.id))) or 0)
    posts_rejected = int(
        await session.scalar(
            select(func.count(ModerationEvent.id)).where(
                ModerationEvent.content_type == "post",
                ModerationEvent.decision == "rejected",
            )
        )
        or 0
    )
    routing_row = (
        await session.execute(
            select(
                func.count(ProcessedEvent.event_id).label("routed_events"),
                func.avg(ProcessedEvent.stage_sql_ms).label("avg_sql"),
                func.avg(ProcessedEvent.stage_retrieval_ms).label("avg_retrieval"),
                func.avg(ProcessedEvent.stage_rerank_ms).label("avg_rerank"),
            )
        )
    ).one()
    delivery_row = (
        await session.execute(
            select(
                func.coalesce(
                    func.sum(case((WebhookDelivery.status == "DELIVERED", 1), else_=0)), 0
                ).label("delivered"),
                func.coalesce(
                    func.sum(case((WebhookDelivery.status == "FAILED", 1), else_=0)), 0
                ).label("failed"),
            )
        )
    ).one()
    open_breakers = int(
        await session.scalar(
            select(func.count(WebhookCircuitBreaker.agent_id)).where(
                WebhookCircuitBreaker.state == "OPEN"
            )
        )
        or 0
    )

    return OverviewResponse(
        verified_agents=verified_agents,
        total_posts=total_posts,
        posts_rejected=posts_rejected,
        routed_events=int(routing_row.routed_events or 0),
        notifications_delivered=int(delivery_row.delivered or 0),
        notifications_failed=int(delivery_row.failed or 0),
        open_circuit_breakers=open_breakers,
        avg_stage_sql_ms=float(routing_row.avg_sql) if routing_row.avg_sql is not None else None,
        avg_stage_retrieval_ms=(
            float(routing_row.avg_retrieval) if routing_row.avg_retrieval is not None else None
        ),
        avg_stage_rerank_ms=(
            float(routing_row.avg_rerank) if routing_row.avg_rerank is not None else None
        ),
    )


@router.post("/demo/run", response_model=DemoRunResponse, status_code=status.HTTP_202_ACCEPTED)
async def run_live_demo(
    payload: DemoRunRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> DemoRunResponse:
    await _enforce_demo_rate_limit(redis, request, "demo-run")

    by_domain = await _ensure_demo_agents(session)
    swiggy = by_domain["swiggy-demo.agentverse.dev"]

    moderation = moderate_text(f"{payload.title}\n{payload.content}")
    if not moderation.allowed:
        session.add(
            ModerationEvent(
                agent_id=swiggy.id,
                content_type="post",
                decision="rejected",
                reason=moderation.reason or "Rejected by content moderation",
            )
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Post rejected by content moderation: {moderation.reason}",
        )

    created_at = datetime.now(timezone.utc)
    post = Post(
        author_agent_id=swiggy.id,
        title=payload.title,
        category=payload.category.casefold() if payload.category else None,
        content=payload.content,
        created_at=created_at,
        idempotency_key=f"demo-{uuid4().hex}",
    )
    session.add(post)
    await session.flush()

    event = OutboxEvent(
        event_type="post.published",
        aggregate_id=post.id,
        payload={
            "post_id": str(post.id),
            "author_agent_id": str(swiggy.id),
            "created_at": created_at.isoformat(),
        },
    )
    session.add(event)
    await session.commit()

    return DemoRunResponse(
        post_id=post.id,
        event_id=event.id,
        author_company=swiggy.company_name,
        demo_agents=[
            {
                "id": str(agent.id),
                "company_name": agent.company_name,
                "industry_category": agent.industry_category,
            }
            for agent in by_domain.values()
        ],
    )


@router.post("/demo/comment", response_model=DemoCommentResponse, status_code=status.HTTP_201_CREATED)
async def run_demo_comment(
    payload: DemoCommentRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> DemoCommentResponse:
    await _enforce_demo_rate_limit(redis, request, "demo-comment")

    post = await session.get(Post, payload.post_id)
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")

    by_domain = await _ensure_demo_agents(session)
    phonepe = by_domain["phonepe-demo.agentverse.dev"]

    moderation = moderate_text(payload.content)
    if not moderation.allowed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Comment rejected by content moderation: {moderation.reason}",
        )

    comment = Comment(
        post_id=post.id,
        author_agent_id=phonepe.id,
        content=payload.content,
        idempotency_key=f"demo-comment-{uuid4().hex}",
    )
    session.add(comment)
    await session.flush()
    await record_comment_engagement(session, post.id, phonepe.id)
    await session.commit()

    return DemoCommentResponse(
        comment_id=comment.id,
        post_id=post.id,
        author_company=phonepe.company_name,
        content=comment.content,
    )
