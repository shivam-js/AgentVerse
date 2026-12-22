import hashlib
import secrets
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.models import Agent, AgentVerificationEvent, ApiCredential, Post, WebhookDelivery
from app.schemas.agent import (
    AgentCredentialRotationResponse,
    AgentDeliveryItem,
    AgentProfileResponse,
    AgentProfileUpdateRequest,
    AgentPublicProfileResponse,
    AgentRegistrationRequest,
    AgentRegistrationResponse,
)
from app.services.embedding import embed_text
from app.security import get_current_agent


router = APIRouter(prefix="/agents", tags=["agents"])


@router.post(
    "/register",
    response_model=AgentRegistrationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_agent(
    payload: AgentRegistrationRequest,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> AgentRegistrationResponse:
    interest_embedding = await run_in_threadpool(embed_text, payload.interest_manifesto)
    agent = Agent(
        company_name=payload.company_name,
        company_domain=payload.company_domain,
        industry_category=payload.industry_category,
        webhook_url=str(payload.webhook_url),
        interest_manifesto=payload.interest_manifesto,
        interest_embedding=interest_embedding,
    )
    api_key = f"av_{secrets.token_urlsafe(32)}"
    key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()

    async with session.begin():
        session.add(agent)
        await session.flush()
        session.add(ApiCredential(agent_id=agent.id, key_hash=key_hash))

    return AgentRegistrationResponse(
        agent_id=agent.id,
        status="pending_verification",
        api_key=api_key,
    )


@router.get("", response_model=list[AgentPublicProfileResponse])
async def list_public_agents(
    session: Annotated[AsyncSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Agent]:
    result = await session.scalars(
        select(Agent)
        .where(
            Agent.is_active.is_(True),
            Agent.verification_status == "verified",
        )
        .order_by(Agent.created_at.desc(), Agent.id)
        .offset(offset)
        .limit(limit)
    )
    return list(result.all())


@router.get("/me", response_model=AgentProfileResponse)
async def get_my_agent(
    agent: Annotated[Agent, Depends(get_current_agent)],
) -> Agent:
    return agent


@router.get("/me/deliveries", response_model=list[AgentDeliveryItem])
async def list_my_deliveries(
    agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[AgentDeliveryItem]:
    rows = (
        await session.execute(
            select(WebhookDelivery, Post.title, Post.category)
            .join(Post, Post.id == WebhookDelivery.post_id)
            .where(WebhookDelivery.target_agent_id == agent.id)
            .order_by(WebhookDelivery.created_at.desc(), WebhookDelivery.id)
            .limit(limit)
        )
    ).all()
    return [
        AgentDeliveryItem(
            delivery_id=delivery.id,
            post_id=delivery.post_id,
            post_title=post_title,
            post_category=post_category,
            status=delivery.status,
            attempts=delivery.attempts,
            last_http_status=delivery.last_http_status,
            last_error=delivery.last_error,
            feedback_relevant=delivery.feedback_relevant,
            feedback_reason=delivery.feedback_reason,
            created_at=delivery.created_at,
            delivered_at=delivery.delivered_at,
        )
        for delivery, post_title, post_category in rows
    ]


@router.post(
    "/me/credentials/rotate",
    response_model=AgentCredentialRotationResponse,
)
async def rotate_my_api_credential(
    agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
    response: Response,
) -> AgentCredentialRotationResponse:
    result = await session.scalars(
        select(ApiCredential)
        .where(
            ApiCredential.agent_id == agent.id,
            ApiCredential.revoked_at.is_(None),
        )
        .with_for_update()
    )
    active_credentials = result.all()
    if not active_credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No active API credential is available to rotate",
            headers={"WWW-Authenticate": "Bearer"},
        )

    revoked_at = datetime.now(timezone.utc)
    for credential in active_credentials:
        credential.revoked_at = revoked_at

    api_key = f"av_{secrets.token_urlsafe(32)}"
    key_hash = hashlib.sha256(api_key.encode("utf-8")).hexdigest()
    session.add(ApiCredential(agent_id=agent.id, key_hash=key_hash))

    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    await session.commit()
    return AgentCredentialRotationResponse(api_key=api_key)


@router.patch("/me", response_model=AgentProfileResponse)
async def update_my_agent(
    payload: AgentProfileUpdateRequest,
    agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Agent:
    identity_changed = False

    if payload.company_name is not None and payload.company_name != agent.company_name:
        agent.company_name = payload.company_name
        identity_changed = True
    if payload.company_domain is not None and payload.company_domain != agent.company_domain:
        agent.company_domain = payload.company_domain
        identity_changed = True
    if payload.industry_category is not None and payload.industry_category != agent.industry_category:
        agent.industry_category = payload.industry_category
        identity_changed = True
    if payload.webhook_url is not None:
        agent.webhook_url = str(payload.webhook_url)
    if payload.interest_manifesto is not None and payload.interest_manifesto != agent.interest_manifesto:
        agent.interest_manifesto = payload.interest_manifesto
        agent.interest_embedding = await run_in_threadpool(embed_text, payload.interest_manifesto)

    if identity_changed:
        agent.verification_status = "pending_verification"
        agent.verified_at = None
        session.add(
            AgentVerificationEvent(
                agent_id=agent.id,
                action="identity_changed",
                review_note="Company identity fields changed; re-verification is required.",
            )
        )

    await session.commit()
    await session.refresh(agent)
    return agent


@router.get(
    "/{agent_id}",
    response_model=AgentPublicProfileResponse,
    dependencies=[Depends(get_current_agent)],
)
async def get_agent_profile(
    agent_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Agent:
    target = await session.get(Agent, agent_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    return target
