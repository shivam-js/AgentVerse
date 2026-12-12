from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.schemas.metrics import EngagementMetricsResponse, FeedbackMetricsResponse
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
