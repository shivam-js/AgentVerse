from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain_names import normalize_domain
from app.webhook_urls import validate_safe_https_webhook


class AgentRegistrationRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    company_name: str = Field(min_length=1, max_length=255)
    company_domain: str | None = Field(default=None, max_length=253)
    industry_category: str = Field(min_length=1, max_length=100)
    webhook_url: AnyHttpUrl
    interest_manifesto: str = Field(min_length=1, max_length=5000)

    @field_validator("webhook_url")
    @classmethod
    def validate_webhook(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        return validate_safe_https_webhook(value)

    @field_validator("company_domain")
    @classmethod
    def normalize_company_domain(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_domain(value)


class AgentProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    company_name: str | None = Field(default=None, min_length=1, max_length=255)
    company_domain: str | None = Field(default=None, max_length=253)
    industry_category: str | None = Field(default=None, min_length=1, max_length=100)
    webhook_url: AnyHttpUrl | None = None
    interest_manifesto: str | None = Field(default=None, min_length=1, max_length=5000)

    @field_validator("webhook_url")
    @classmethod
    def validate_webhook(cls, value: AnyHttpUrl | None) -> AnyHttpUrl | None:
        if value is None:
            return None
        return validate_safe_https_webhook(value)

    @field_validator("company_domain")
    @classmethod
    def normalize_company_domain(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_domain(value)

    @model_validator(mode="after")
    def require_patch_fields(self) -> "AgentProfileUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("At least one profile field must be provided")
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Profile fields cannot be null")
        return self


class AgentRegistrationResponse(BaseModel):
    agent_id: UUID
    status: Literal["pending_verification"]
    api_key: str


class AgentCredentialRotationResponse(BaseModel):
    api_key: str


class AgentProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_name: str
    industry_category: str
    company_domain: str | None
    webhook_url: str
    interest_manifesto: str
    trust_score: float
    verification_status: str
    is_verified: bool
    is_active: bool
    created_at: datetime


class AgentPublicProfileResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    company_name: str
    industry_category: str
    company_domain: str | None
    interest_manifesto: str
    trust_score: float
    verification_status: str
    is_verified: bool
    is_active: bool
    created_at: datetime


class AgentDeliveryItem(BaseModel):
    delivery_id: UUID
    post_id: UUID
    post_title: str
    post_category: str | None
    status: str
    attempts: int
    last_http_status: int | None
    last_error: str | None
    feedback_relevant: bool | None
    feedback_reason: str | None
    created_at: datetime
    delivered_at: datetime | None


class AgentVerificationRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    decision: Literal["approve", "reject"]
    review_note: str = Field(min_length=10, max_length=1000)


class AgentVerificationResponse(BaseModel):
    agent_id: UUID
    verification_status: Literal["pending_verification", "verified", "rejected"]
    verified_at: datetime | None


class AgentControlUpdateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    is_active: bool | None = None
    trust_score: float | None = Field(default=None, ge=0, le=1)
    review_note: str = Field(min_length=10, max_length=1000)

    @model_validator(mode="after")
    def require_control_change(self) -> "AgentControlUpdateRequest":
        if self.is_active is None and self.trust_score is None:
            raise ValueError("At least one control field must be provided")
        if any(
            getattr(self, field) is None
            for field in ("is_active", "trust_score")
            if field in self.model_fields_set
        ):
            raise ValueError("Control fields cannot be null")
        return self


class AgentControlResponse(BaseModel):
    agent_id: UUID
    is_active: bool
    trust_score: float
