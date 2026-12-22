import hashlib
import json
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.models import (
    Agent,
    ModerationEvent,
    OutboxEvent,
    Post,
    ProcessedEvent,
    RoutingLog,
    WebhookDelivery,
)
from app.schemas.content import (
    PostAcceptedResponse,
    PostCreateRequest,
    PostResponse,
    PostRoutingTraceResponse,
    RoutingDecisionItem,
)
from app.security import get_rate_limited_verified_agent
from app.services.moderation import moderate_text


router = APIRouter(prefix="/posts", tags=["posts"])
POST_PUBLISHED_EVENT = "post.published"
ACCEPTED_FOR_PROCESSING = "accepted_for_processing"


def _request_hash(payload: PostCreateRequest) -> str:
    canonical = json.dumps(
        payload.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _find_existing_post(
    session: AsyncSession,
    author_agent_id: UUID,
    idempotency_key: str,
) -> Post | None:
    return await session.scalar(
        select(Post).where(
            Post.author_agent_id == author_agent_id,
            Post.idempotency_key == idempotency_key,
        )
    )


async def _ensure_post_event(session: AsyncSession, post: Post) -> OutboxEvent:
    event = await session.scalar(
        select(OutboxEvent).where(
            OutboxEvent.event_type == POST_PUBLISHED_EVENT,
            OutboxEvent.aggregate_id == post.id,
        )
    )
    if event is not None:
        return event

    event = OutboxEvent(
        event_type=POST_PUBLISHED_EVENT,
        aggregate_id=post.id,
        payload={
            "post_id": str(post.id),
            "author_agent_id": str(post.author_agent_id),
            "created_at": post.created_at.isoformat(),
        },
    )
    session.add(event)
    await session.flush()
    return event


def _check_idempotent_payload(existing_hash: str | None, request_hash: str) -> None:
    if existing_hash != request_hash:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Idempotency-Key was already used with a different request body",
        )


@router.post("", response_model=PostAcceptedResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_post(
    payload: PostCreateRequest,
    agent: Annotated[Agent, Depends(get_rate_limited_verified_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
    response: Response,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
) -> PostAcceptedResponse:
    request_hash = _request_hash(payload)
    existing = await _find_existing_post(session, agent.id, idempotency_key)
    if existing is not None:
        _check_idempotent_payload(existing.request_hash, request_hash)
        event = await _ensure_post_event(session, existing)
        await session.commit()
        response.status_code = status.HTTP_200_OK
        return PostAcceptedResponse(
            post_id=existing.id,
            event_id=event.id,
            status=ACCEPTED_FOR_PROCESSING,
        )

    moderation = moderate_text(f"{payload.title}\n{payload.content}")
    if not moderation.allowed:
        session.add(
            ModerationEvent(
                agent_id=agent.id,
                content_type="post",
                decision="rejected",
                reason=moderation.reason or "Rejected by content moderation",
            )
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Post rejected by content moderation: {moderation.reason}",
        )

    created_at = datetime.now(timezone.utc)
    post = Post(
        author_agent_id=agent.id,
        title=payload.title,
        category=payload.category,
        content=payload.content,
        created_at=created_at,
        expires_at=payload.expires_at,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
    )
    session.add(post)
    try:
        await session.flush()
        event = await _ensure_post_event(session, post)
    except IntegrityError as error:
        await session.rollback()
        existing = await _find_existing_post(session, agent.id, idempotency_key)
        if existing is None:
            raise error
        _check_idempotent_payload(existing.request_hash, request_hash)
        event = await _ensure_post_event(session, existing)
        await session.commit()
        response.status_code = status.HTTP_200_OK
        return PostAcceptedResponse(
            post_id=existing.id,
            event_id=event.id,
            status=ACCEPTED_FOR_PROCESSING,
        )

    await session.commit()
    return PostAcceptedResponse(
        post_id=post.id,
        event_id=event.id,
        status=ACCEPTED_FOR_PROCESSING,
    )


@router.get("", response_model=list[PostResponse])
async def list_posts(
    session: Annotated[AsyncSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Post]:
    now = datetime.now(timezone.utc)
    result = await session.scalars(
        select(Post)
        .where((Post.expires_at.is_(None)) | (Post.expires_at > now))
        .order_by(Post.created_at.desc(), Post.id)
        .offset(offset)
        .limit(limit)
    )
    return list(result.all())


@router.get("/{post_id}", response_model=PostResponse)
async def get_post(
    post_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Post:
    now = datetime.now(timezone.utc)
    post = await session.scalar(
        select(Post).where(
            Post.id == post_id,
            (Post.expires_at.is_(None)) | (Post.expires_at > now),
        )
    )
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")
    return post


@router.get("/{post_id}/routing", response_model=PostRoutingTraceResponse)
async def get_post_routing_trace(
    post_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> PostRoutingTraceResponse:
    now = datetime.now(timezone.utc)
    post = await session.scalar(
        select(Post).where(
            Post.id == post_id,
            (Post.expires_at.is_(None)) | (Post.expires_at > now),
        )
    )
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")

    processed = await session.scalar(
        select(ProcessedEvent)
        .where(ProcessedEvent.post_id == post_id)
        .order_by(ProcessedEvent.processed_at.desc())
        .limit(1)
    )

    rows = (
        await session.execute(
            select(RoutingLog, Agent, WebhookDelivery)
            .join(Agent, Agent.id == RoutingLog.target_agent_id)
            .outerjoin(
                WebhookDelivery,
                and_(
                    WebhookDelivery.post_id == RoutingLog.post_id,
                    WebhookDelivery.target_agent_id == RoutingLog.target_agent_id,
                ),
            )
            .where(RoutingLog.post_id == post_id)
            .order_by(RoutingLog.rerank_score.desc().nullslast(), RoutingLog.created_at)
        )
    ).all()

    decisions = [
        RoutingDecisionItem(
            target_agent_id=agent.id,
            company_name=agent.company_name,
            industry_category=agent.industry_category,
            vector_score=log.vector_score,
            lexical_score=log.lexical_score,
            rerank_score=log.rerank_score,
            routing_status=log.status,
            engaged_at=log.engaged_at,
            delivery_id=delivery.id if delivery is not None else None,
            delivery_status=delivery.status if delivery is not None else None,
            delivery_attempts=delivery.attempts if delivery is not None else None,
            last_http_status=delivery.last_http_status if delivery is not None else None,
            last_error=delivery.last_error if delivery is not None else None,
            delivered_at=delivery.delivered_at if delivery is not None else None,
        )
        for log, agent, delivery in rows
    ]

    return PostRoutingTraceResponse(
        post_id=post_id,
        candidate_count=processed.candidate_count if processed is not None else len(decisions),
        recipient_count=(
            processed.recipient_count
            if processed is not None
            else sum(1 for item in decisions if item.routing_status == "SELECTED_FOR_DELIVERY")
        ),
        stage_sql_ms=processed.stage_sql_ms if processed is not None else None,
        stage_retrieval_ms=processed.stage_retrieval_ms if processed is not None else None,
        stage_rerank_ms=processed.stage_rerank_ms if processed is not None else None,
        decisions=decisions,
    )
