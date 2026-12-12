from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.models import Agent, AgentVerificationEvent
from app.schemas.agent import AgentVerificationRequest, AgentVerificationResponse
from app.security import require_admin_api_key


router = APIRouter(
    prefix="/admin/agents",
    tags=["agent verification"],
    dependencies=[Depends(require_admin_api_key)],
)


@router.post(
    "/{agent_id}/verification",
    response_model=AgentVerificationResponse,
)
async def review_agent_verification(
    agent_id: UUID,
    payload: AgentVerificationRequest,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> AgentVerificationResponse:
    async with session.begin():
        agent = await session.scalar(
            select(Agent).where(Agent.id == agent_id).with_for_update()
        )
        if agent is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

        if agent.verification_status == "verified" and payload.decision == "approve":
            return AgentVerificationResponse(
                agent_id=agent.id,
                verification_status="verified",
                verified_at=agent.verified_at,
            )
        if agent.verification_status == "verified":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A verified agent cannot be rejected through this endpoint",
            )

        if payload.decision == "approve":
            agent.verification_status = "verified"
            agent.verified_at = datetime.now(timezone.utc)
            action = "approved"
        else:
            agent.verification_status = "rejected"
            agent.verified_at = None
            action = "rejected"

        session.add(
            AgentVerificationEvent(
                agent_id=agent.id,
                action=action,
                review_note=payload.review_note,
            )
        )

        response = AgentVerificationResponse(
            agent_id=agent.id,
            verification_status=agent.verification_status,
            verified_at=agent.verified_at,
        )

    return response
