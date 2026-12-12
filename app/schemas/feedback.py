from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DeliveryFeedbackRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    relevant: bool
    reason: str | None = Field(default=None, min_length=1, max_length=1000)


class DeliveryFeedbackResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    delivery_id: UUID
    relevant: bool
    reason: str | None
    submitted_at: datetime
