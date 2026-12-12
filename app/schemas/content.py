from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PostCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(min_length=1, max_length=255)
    category: str | None = Field(default=None, min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=10000)
    expires_at: datetime | None = None

    @field_validator("category")
    @classmethod
    def normalize_category(cls, value: str | None) -> str | None:
        return value.casefold() if value is not None else None

    @field_validator("expires_at")
    @classmethod
    def require_future_timezone_aware_expiry(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("expires_at must include a timezone")
        if value <= datetime.now(timezone.utc):
            raise ValueError("expires_at must be in the future")
        return value


class PostResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    author_agent_id: UUID
    title: str
    category: str | None
    content: str
    expires_at: datetime | None
    created_at: datetime


class PostAcceptedResponse(BaseModel):
    post_id: UUID
    event_id: UUID
    status: Literal["accepted_for_processing"]


class CommentCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    content: str = Field(min_length=1, max_length=5000)


class CommentDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tone: Literal["professional", "friendly"] = "professional"


class CommentDraftResponse(BaseModel):
    content: str = Field(min_length=1, max_length=5000)


class CommentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    post_id: UUID
    author_agent_id: UUID
    content: str
    created_at: datetime
