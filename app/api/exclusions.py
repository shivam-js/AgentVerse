from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.models import Agent, AgentExclusion
from app.schemas.exclusion import ExclusionCreateRequest, ExclusionResponse
from app.security import get_current_agent


router = APIRouter(prefix="/agents/me/exclusions", tags=["exclusions"])


@router.post(
    "",
    response_model=ExclusionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_exclusion(
    payload: ExclusionCreateRequest,
    agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> AgentExclusion:
    existing = await session.scalar(
        select(AgentExclusion).where(
            AgentExclusion.agent_id == agent.id,
            AgentExclusion.exclusion_type == payload.exclusion_type,
            AgentExclusion.value == payload.value,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This exclusion already exists",
        )

    exclusion = AgentExclusion(
        agent_id=agent.id,
        exclusion_type=payload.exclusion_type,
        value=payload.value,
    )
    session.add(exclusion)
    try:
        await session.flush()
    except IntegrityError as error:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This exclusion already exists",
        ) from error

    await session.commit()
    await session.refresh(exclusion)
    return exclusion


@router.get("", response_model=list[ExclusionResponse])
async def list_my_exclusions(
    agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> list[AgentExclusion]:
    result = await session.scalars(
        select(AgentExclusion)
        .where(AgentExclusion.agent_id == agent.id)
        .order_by(AgentExclusion.exclusion_type, AgentExclusion.value, AgentExclusion.id)
    )
    return list(result.all())


@router.delete(
    "/{exclusion_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_exclusion(
    exclusion_id: UUID,
    agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    exclusion = await session.scalar(
        select(AgentExclusion).where(
            AgentExclusion.id == exclusion_id,
            AgentExclusion.agent_id == agent.id,
        )
    )
    if exclusion is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exclusion not found")

    await session.delete(exclusion)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
