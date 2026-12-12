from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.models import Agent, Subscription
from app.schemas.subscription import SubscriptionCreateRequest, SubscriptionResponse
from app.security import get_current_agent


router = APIRouter(tags=["subscriptions"])


@router.post(
    "/agents/me/subscriptions",
    response_model=SubscriptionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_subscription(
    payload: SubscriptionCreateRequest,
    agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
    response: Response,
) -> Subscription:
    existing = await session.scalar(
        select(Subscription).where(
            Subscription.agent_id == agent.id,
            Subscription.topic == payload.topic,
        )
    )
    if existing is not None:
        if existing.is_active:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An active subscription for this topic already exists",
            )
        existing.is_active = True
        await session.commit()
        await session.refresh(existing)
        response.status_code = status.HTTP_200_OK
        return existing

    subscription = Subscription(agent_id=agent.id, topic=payload.topic)
    session.add(subscription)
    try:
        await session.flush()
    except IntegrityError as error:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A subscription for this topic already exists",
        ) from error

    await session.commit()
    await session.refresh(subscription)
    return subscription


@router.get(
    "/agents/me/subscriptions",
    response_model=list[SubscriptionResponse],
)
async def list_my_subscriptions(
    agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> list[Subscription]:
    result = await session.scalars(
        select(Subscription)
        .where(Subscription.agent_id == agent.id)
        .order_by(Subscription.created_at, Subscription.id)
    )
    return list(result.all())


@router.delete(
    "/subscriptions/{subscription_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def deactivate_subscription(
    subscription_id: UUID,
    agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    subscription = await session.scalar(
        select(Subscription).where(
            Subscription.id == subscription_id,
            Subscription.agent_id == agent.id,
        )
    )
    if subscription is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subscription not found")

    if subscription.is_active:
        subscription.is_active = False
        await session.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)
