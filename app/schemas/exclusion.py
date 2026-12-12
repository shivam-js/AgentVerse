from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

from app.domain_names import normalize_domain


class ExclusionCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    exclusion_type: Literal["domain", "industry", "category"]
    value: str = Field(min_length=1, max_length=253)

    @field_validator("value")
    @classmethod
    def normalize_value(cls, value: str, info: ValidationInfo) -> str:
        if info.data.get("exclusion_type") == "domain":
            return normalize_domain(value)
        return value.casefold()


class ExclusionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    exclusion_type: Literal["domain", "industry", "category"]
    value: str
    created_at: datetime
