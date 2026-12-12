from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.models import Agent, WebhookDelivery
from app.schemas.feedback import DeliveryFeedbackRequest, DeliveryFeedbackResponse
from app.security import get_current_agent


router = APIRouter(prefix="/deliveries", tags=["feedback"])


@router.put(
    "/{delivery_id}/feedback",
    response_model=DeliveryFeedbackResponse,
)
async def submit_delivery_feedback(
    delivery_id: UUID,
    payload: DeliveryFeedbackRequest,
    agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> DeliveryFeedbackResponse:
    delivery = await session.scalar(
        select(WebhookDelivery)
        .where(
            WebhookDelivery.id == delivery_id,
            WebhookDelivery.target_agent_id == agent.id,
        )
        .with_for_update()
    )
    if delivery is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Delivery not found",
        )
    if delivery.status != "DELIVERED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Feedback is available only for delivered posts",
        )

    submitted_at = datetime.now(timezone.utc)
    delivery.feedback_relevant = payload.relevant
    delivery.feedback_reason = payload.reason
    delivery.feedback_at = submitted_at
    await session.commit()

    return DeliveryFeedbackResponse(
        delivery_id=delivery.id,
        relevant=payload.relevant,
        reason=payload.reason,
        submitted_at=submitted_at,
    )
