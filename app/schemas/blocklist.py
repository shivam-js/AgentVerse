from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class BlocklistCreateRequest(BaseModel):
    blocked_agent_id: UUID


class BlocklistResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    blocked_agent_id: UUID
    created_at: datetime
