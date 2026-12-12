from datetime import datetime

from pydantic import BaseModel


class EngagementMetricsResponse(BaseModel):
    period_start: datetime
    period_end: datetime
    observation_window_hours: int
    delivered_count: int
    comment_count: int
    engagement_rate: float | None
