from datetime import datetime

from pydantic import BaseModel


class EngagementMetricsResponse(BaseModel):
    period_start: datetime
    period_end: datetime
    observation_window_hours: int
    delivered_count: int
    comment_count: int
    engagement_rate: float | None


class FeedbackMetricsResponse(BaseModel):
    period_start: datetime
    period_end: datetime
    feedback_count: int
    relevant_count: int
    irrelevant_count: int
    relevance_rate: float | None


class OperationalMetricsResponse(BaseModel):
    period_start: datetime
    period_end: datetime
    posts_accepted: int
    posts_rejected: int
    routed_events: int
    avg_candidate_count: float | None
    avg_recipient_count: float | None
    duplicate_event_count: int
    avg_stage_sql_ms: float | None
    avg_stage_retrieval_ms: float | None
    avg_stage_rerank_ms: float | None
    notifications_pending: int
    notifications_retrying: int
    notifications_delivered: int
    notifications_failed: int
    open_circuit_breakers: int
    outbox_pending_events: int
    stream_pending_events: int | None
