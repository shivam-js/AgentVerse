from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db, get_redis
from app.config import settings
from app.models import (
    ModerationEvent,
    OutboxEvent,
    Post,
    ProcessedEvent,
    WebhookCircuitBreaker,
    WebhookDelivery,
)
from app.schemas.metrics import (
    EngagementMetricsResponse,
    FeedbackMetricsResponse,
    OperationalMetricsResponse,
)
from app.security import require_admin_api_key
from app.services.engagement import (
    ENGAGEMENT_OBSERVATION_WINDOW,
    engagement_metrics_statement,
)
from app.services.feedback_metrics import feedback_metrics_statement


router = APIRouter(
    prefix="/admin/metrics",
    tags=["admin metrics"],
    dependencies=[Depends(require_admin_api_key)],
)


@router.get("/engagement", response_model=EngagementMetricsResponse)
async def get_engagement_metrics(
    session: Annotated[AsyncSession, Depends(get_db)],
    reporting_days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> EngagementMetricsResponse:
    statement, period_start, period_end = engagement_metrics_statement(
        datetime.now(timezone.utc),
        reporting_days,
    )
    result = await session.execute(statement)
    row = result.one()
    delivered_count = int(row.delivered_count)
    comment_count = int(row.comment_count)

    return EngagementMetricsResponse(
        period_start=period_start,
        period_end=period_end,
        observation_window_hours=int(ENGAGEMENT_OBSERVATION_WINDOW.total_seconds() // 3600),
        delivered_count=delivered_count,
        comment_count=comment_count,
        engagement_rate=comment_count / delivered_count if delivered_count else None,
    )


@router.get("/feedback", response_model=FeedbackMetricsResponse)
async def get_feedback_metrics(
    session: Annotated[AsyncSession, Depends(get_db)],
    reporting_days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> FeedbackMetricsResponse:
    statement, period_start, period_end = feedback_metrics_statement(
        datetime.now(timezone.utc),
        reporting_days,
    )
    result = await session.execute(statement)
    row = result.one()
    feedback_count = int(row.feedback_count)
    relevant_count = int(row.relevant_count)
    irrelevant_count = int(row.irrelevant_count)

    return FeedbackMetricsResponse(
        period_start=period_start,
        period_end=period_end,
        feedback_count=feedback_count,
        relevant_count=relevant_count,
        irrelevant_count=irrelevant_count,
        relevance_rate=relevant_count / feedback_count if feedback_count else None,
    )


@router.get("/operations", response_model=OperationalMetricsResponse)
async def get_operational_metrics(
    session: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis)],
    reporting_days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> OperationalMetricsResponse:
    period_end = datetime.now(timezone.utc)
    period_start = period_end - timedelta(days=reporting_days)

    posts_accepted = int(
        await session.scalar(
            select(func.count(Post.id)).where(Post.created_at >= period_start)
        )
        or 0
    )
    posts_rejected = int(
        await session.scalar(
            select(func.count(ModerationEvent.id)).where(
                ModerationEvent.content_type == "post",
                ModerationEvent.decision == "rejected",
                ModerationEvent.created_at >= period_start,
            )
        )
        or 0
    )

    routing_row = (
        await session.execute(
            select(
                func.count(ProcessedEvent.event_id).label("routed_events"),
                func.avg(ProcessedEvent.candidate_count).label("avg_candidate_count"),
                func.avg(ProcessedEvent.recipient_count).label("avg_recipient_count"),
                func.coalesce(func.sum(ProcessedEvent.duplicate_count), 0).label("duplicate_event_count"),
                func.avg(ProcessedEvent.stage_sql_ms).label("avg_stage_sql_ms"),
                func.avg(ProcessedEvent.stage_retrieval_ms).label("avg_stage_retrieval_ms"),
                func.avg(ProcessedEvent.stage_rerank_ms).label("avg_stage_rerank_ms"),
            ).where(ProcessedEvent.processed_at >= period_start)
        )
    ).one()

    delivery_row = (
        await session.execute(
            select(
                func.coalesce(func.sum(case((WebhookDelivery.status == "PENDING", 1), else_=0)), 0).label("pending"),
                func.coalesce(func.sum(case((WebhookDelivery.status == "RETRYING", 1), else_=0)), 0).label("retrying"),
                func.coalesce(func.sum(case((WebhookDelivery.status == "DELIVERED", 1), else_=0)), 0).label("delivered"),
                func.coalesce(func.sum(case((WebhookDelivery.status == "FAILED", 1), else_=0)), 0).label("failed"),
            ).where(WebhookDelivery.created_at >= period_start)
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
    outbox_pending = int(
        await session.scalar(
            select(func.count(OutboxEvent.id)).where(OutboxEvent.published_at.is_(None))
        )
        or 0
    )

    stream_pending: int | None = None
    try:
        pending_info = await redis.xpending(
            settings.event_stream_name,
            settings.routing_consumer_group,
        )
        if isinstance(pending_info, dict):
            stream_pending = int(pending_info.get("pending", 0))
    except RedisError:
        stream_pending = None

    return OperationalMetricsResponse(
        period_start=period_start,
        period_end=period_end,
        posts_accepted=posts_accepted,
        posts_rejected=posts_rejected,
        routed_events=int(routing_row.routed_events or 0),
        avg_candidate_count=(
            float(routing_row.avg_candidate_count)
            if routing_row.avg_candidate_count is not None
            else None
        ),
        avg_recipient_count=(
            float(routing_row.avg_recipient_count)
            if routing_row.avg_recipient_count is not None
            else None
        ),
        duplicate_event_count=int(routing_row.duplicate_event_count or 0),
        avg_stage_sql_ms=(
            float(routing_row.avg_stage_sql_ms)
            if routing_row.avg_stage_sql_ms is not None
            else None
        ),
        avg_stage_retrieval_ms=(
            float(routing_row.avg_stage_retrieval_ms)
            if routing_row.avg_stage_retrieval_ms is not None
            else None
        ),
        avg_stage_rerank_ms=(
            float(routing_row.avg_stage_rerank_ms)
            if routing_row.avg_stage_rerank_ms is not None
            else None
        ),
        notifications_pending=int(delivery_row.pending or 0),
        notifications_retrying=int(delivery_row.retrying or 0),
        notifications_delivered=int(delivery_row.delivered or 0),
        notifications_failed=int(delivery_row.failed or 0),
        open_circuit_breakers=open_breakers,
        outbox_pending_events=outbox_pending,
        stream_pending_events=stream_pending,
    )
