from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.models import Agent, AgentControlEvent, AgentVerificationEvent
from app.schemas.agent import (
    AgentControlResponse,
    AgentControlUpdateRequest,
    AgentProfileResponse,
    AgentVerificationRequest,
    AgentVerificationResponse,
)
from app.security import require_admin_api_key


router = APIRouter(
    prefix="/admin/agents",
    tags=["agent verification"],
    dependencies=[Depends(require_admin_api_key)],
)


@router.get("", response_model=list[AgentProfileResponse])
async def list_admin_agents(
    session: Annotated[AsyncSession, Depends(get_db)],
    verification_status: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Agent]:
    statement = select(Agent)
    if verification_status:
        statement = statement.where(Agent.verification_status == verification_status)
    result = await session.scalars(
        statement.order_by(Agent.created_at.desc(), Agent.id).offset(offset).limit(limit)
    )
    return list(result.all())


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


@router.patch(
    "/{agent_id}/controls",
    response_model=AgentControlResponse,
)
async def update_agent_controls(
    agent_id: UUID,
    payload: AgentControlUpdateRequest,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> AgentControlResponse:
    async with session.begin():
        agent = await session.scalar(
            select(Agent).where(Agent.id == agent_id).with_for_update()
        )
        if agent is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

        if payload.is_active is not None and payload.is_active != agent.is_active:
            session.add(
                AgentControlEvent(
                    agent_id=agent.id,
                    action="active_status",
                    previous_value=str(agent.is_active).lower(),
                    new_value=str(payload.is_active).lower(),
                    review_note=payload.review_note,
                )
            )
            agent.is_active = payload.is_active

        if payload.trust_score is not None and payload.trust_score != agent.trust_score:
            session.add(
                AgentControlEvent(
                    agent_id=agent.id,
                    action="trust_score",
                    previous_value=format(agent.trust_score, ".8g"),
                    new_value=format(payload.trust_score, ".8g"),
                    review_note=payload.review_note,
                )
            )
            agent.trust_score = payload.trust_score

        response = AgentControlResponse(
            agent_id=agent.id,
            is_active=agent.is_active,
            trust_score=agent.trust_score,
        )

    return response
