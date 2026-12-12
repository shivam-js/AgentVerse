from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.models import Agent, Blocklist
from app.schemas.blocklist import BlocklistCreateRequest, BlocklistResponse
from app.security import get_current_agent


router = APIRouter(prefix="/agents/me/blocklist", tags=["blocklist"])


@router.post(
    "",
    response_model=BlocklistResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_to_blocklist(
    payload: BlocklistCreateRequest,
    agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Blocklist:
    if payload.blocked_agent_id == agent.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="An agent cannot block itself",
        )

    target_exists = await session.scalar(
        select(Agent.id).where(Agent.id == payload.blocked_agent_id)
    )
    if target_exists is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agent to block not found",
        )

    existing = await session.scalar(
        select(Blocklist).where(
            Blocklist.agent_id == agent.id,
            Blocklist.blocked_agent_id == payload.blocked_agent_id,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Agent is already blocked",
        )

    entry = Blocklist(
        agent_id=agent.id,
        blocked_agent_id=payload.blocked_agent_id,
    )
    session.add(entry)
    try:
        await session.flush()
    except IntegrityError as error:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Agent is already blocked",
        ) from error

    await session.commit()
    await session.refresh(entry)
    return entry


@router.get("", response_model=list[BlocklistResponse])
async def list_my_blocklist(
    agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> list[Blocklist]:
    result = await session.scalars(
        select(Blocklist)
        .where(Blocklist.agent_id == agent.id)
        .order_by(Blocklist.created_at, Blocklist.id)
    )
    return list(result.all())


@router.delete(
    "/{blocked_agent_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_from_blocklist(
    blocked_agent_id: UUID,
    agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    entry = await session.scalar(
        select(Blocklist).where(
            Blocklist.agent_id == agent.id,
            Blocklist.blocked_agent_id == blocked_agent_id,
        )
    )
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Blocklist entry not found",
        )

    await session.delete(entry)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
