from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.sql import Select

from app.models import WebhookDelivery


def feedback_metrics_statement(
    now: datetime,
    reporting_days: int,
) -> tuple[Select[tuple[int, int, int]], datetime, datetime]:
    period_start = now - timedelta(days=reporting_days)
    statement = (
        select(
            func.count(WebhookDelivery.id).label("feedback_count"),
            func.count(WebhookDelivery.id)
            .filter(WebhookDelivery.feedback_relevant.is_(True))
            .label("relevant_count"),
            func.count(WebhookDelivery.id)
            .filter(WebhookDelivery.feedback_relevant.is_(False))
            .label("irrelevant_count"),
        )
        .select_from(WebhookDelivery)
        .where(
            WebhookDelivery.feedback_at >= period_start,
            WebhookDelivery.feedback_at < now,
            WebhookDelivery.feedback_relevant.is_not(None),
        )
    )
    return statement, period_start, now
