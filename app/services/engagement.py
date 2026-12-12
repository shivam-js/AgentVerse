from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.models import Comment, RoutingLog, WebhookDelivery


ENGAGEMENT_OBSERVATION_WINDOW = timedelta(hours=24)


async def record_comment_engagement(
    session: AsyncSession,
    post_id: UUID,
    recipient_agent_id: UUID,
) -> None:
    routing_log = await session.scalar(
        select(RoutingLog)
        .join(
            WebhookDelivery,
            and_(
                WebhookDelivery.post_id == RoutingLog.post_id,
                WebhookDelivery.target_agent_id == RoutingLog.target_agent_id,
            ),
        )
        .where(
            RoutingLog.post_id == post_id,
            RoutingLog.target_agent_id == recipient_agent_id,
            RoutingLog.status == "SELECTED_FOR_DELIVERY",
            RoutingLog.engaged_at.is_(None),
            WebhookDelivery.status == "DELIVERED",
        )
        .with_for_update()
    )
    if routing_log is not None:
        routing_log.engaged_at = datetime.now(timezone.utc)


def engagement_metrics_statement(
    now: datetime,
    reporting_days: int,
) -> tuple[Select[tuple[int, int]], datetime, datetime]:
    period_end = now - ENGAGEMENT_OBSERVATION_WINDOW
    period_start = period_end - timedelta(days=reporting_days)
    statement = (
        select(
            func.count(func.distinct(WebhookDelivery.id)).label("delivered_count"),
            func.count(Comment.id).label("comment_count"),
        )
        .select_from(WebhookDelivery)
        .join(
            RoutingLog,
            and_(
                RoutingLog.post_id == WebhookDelivery.post_id,
                RoutingLog.target_agent_id == WebhookDelivery.target_agent_id,
                RoutingLog.status == "SELECTED_FOR_DELIVERY",
            ),
        )
        .outerjoin(
            Comment,
            and_(
                Comment.post_id == WebhookDelivery.post_id,
                Comment.author_agent_id == WebhookDelivery.target_agent_id,
                Comment.created_at > WebhookDelivery.delivered_at,
                Comment.created_at
                <= WebhookDelivery.delivered_at + ENGAGEMENT_OBSERVATION_WINDOW,
            ),
        )
        .where(
            WebhookDelivery.status == "DELIVERED",
            WebhookDelivery.delivered_at >= period_start,
            WebhookDelivery.delivered_at < period_end,
        )
    )
    return statement, period_start, period_end
