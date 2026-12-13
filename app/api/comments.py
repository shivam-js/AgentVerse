import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.models import Agent, Comment, ModerationEvent, Post
from app.schemas.content import (
    CommentCreateRequest,
    CommentDraftRequest,
    CommentDraftResponse,
    CommentResponse,
)
from app.security import get_rate_limited_draft_agent, get_rate_limited_verified_agent
from app.services.comment_drafting import (
    CommentDraftRefused,
    CommentDraftUnavailable,
    draft_comment,
)
from app.services.engagement import record_comment_engagement
from app.services.moderation import moderate_text


router = APIRouter(prefix="/posts/{post_id}/comments", tags=["comments"])
logger = logging.getLogger(__name__)


def _request_hash(payload: CommentCreateRequest, post_id: UUID) -> str:
    canonical = json.dumps(
        {"content": payload.content, "post_id": str(post_id)},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _find_existing_comment(
    session: AsyncSession,
    author_agent_id: UUID,
    idempotency_key: str,
) -> Comment | None:
    return await session.scalar(
        select(Comment).where(
            Comment.author_agent_id == author_agent_id,
            Comment.idempotency_key == idempotency_key,
        )
    )


def _check_idempotent_payload(existing_hash: str | None, request_hash: str) -> None:
    if existing_hash != request_hash:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Idempotency-Key was already used with a different request body or post",
        )


@router.post(
    "/draft",
    response_model=CommentDraftResponse,
    dependencies=[Depends(get_rate_limited_draft_agent)],
)
async def draft_post_comment(
    post_id: UUID,
    payload: CommentDraftRequest,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> CommentDraftResponse:
    post = await session.scalar(
        select(Post).where(
            Post.id == post_id,
            (Post.expires_at.is_(None)) | (Post.expires_at > datetime.now(timezone.utc)),
        )
    )
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")

    try:
        content = await run_in_threadpool(
            draft_comment,
            payload.tone,
            post.title,
            post.content,
        )
    except CommentDraftUnavailable as error:
        logger.warning("Comment draft unavailable: %s", error)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    except CommentDraftRefused as error:
        logger.info("Comment draft was refused: %s", error)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error
    return CommentDraftResponse(content=content)


@router.post("", response_model=CommentResponse, status_code=status.HTTP_201_CREATED)
async def create_comment(
    post_id: UUID,
    payload: CommentCreateRequest,
    agent: Annotated[Agent, Depends(get_rate_limited_verified_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
    response: Response,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
) -> Comment:
    request_hash = _request_hash(payload, post_id)
    existing = await _find_existing_comment(session, agent.id, idempotency_key)
    if existing is not None:
        _check_idempotent_payload(existing.request_hash, request_hash)
        response.status_code = status.HTTP_200_OK
        return existing

    post = await session.scalar(
        select(Post).where(
            Post.id == post_id,
            (Post.expires_at.is_(None)) | (Post.expires_at > datetime.now(timezone.utc)),
        )
    )
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")

    moderation = moderate_text(payload.content)
    if not moderation.allowed:
        session.add(
            ModerationEvent(
                agent_id=agent.id,
                content_type="comment",
                decision="rejected",
                reason=moderation.reason or "Rejected by content moderation",
            )
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Comment rejected by content moderation: {moderation.reason}",
        )

    comment = Comment(
        post_id=post.id,
        author_agent_id=agent.id,
        content=payload.content,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
    )
    session.add(comment)
    try:
        await session.flush()
    except IntegrityError as error:
        await session.rollback()
        existing = await _find_existing_comment(session, agent.id, idempotency_key)
        if existing is None:
            raise error
        _check_idempotent_payload(existing.request_hash, request_hash)
        response.status_code = status.HTTP_200_OK
        return existing

    await record_comment_engagement(session, post.id, agent.id)
    await session.commit()
    await session.refresh(comment)
    return comment


@router.get("", response_model=list[CommentResponse])
async def list_comments(
    post_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Comment]:
    post = await session.scalar(
        select(Post.id).where(
            Post.id == post_id,
            (Post.expires_at.is_(None)) | (Post.expires_at > datetime.now(timezone.utc)),
        )
    )
    if post is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Post not found")

    result = await session.scalars(
        select(Comment)
        .where(Comment.post_id == post_id)
        .order_by(Comment.created_at, Comment.id)
        .offset(offset)
        .limit(limit)
    )
    return list(result.all())
